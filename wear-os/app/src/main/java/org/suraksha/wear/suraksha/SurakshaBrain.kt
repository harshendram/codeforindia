package org.suraksha.wear.suraksha

import android.annotation.SuppressLint
import android.content.Context
import android.net.wifi.WifiManager
import android.os.Build
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import org.suraksha.wear.audio.AudioBridge
import org.suraksha.wear.data.SurakshaHttp
import org.suraksha.wear.health.FallDetector
import org.suraksha.wear.health.VitalsCollector
import org.suraksha.wear.health.WakeDetector
import org.suraksha.wear.health.WatchVitals
import org.suraksha.wear.ui.SpokenLines

/** What Suraksha is doing on the watch right now. The screen renders this; nothing here needs a screen. */
data class SurakshaState(
    val surakshaLive: Boolean = false,
    val recording: Boolean = false,
    /** A fall is being dealt with: the face goes red. */
    val fallAlert: Boolean = false,
    val fallArmed: Boolean = true,
    val measuringVitals: Boolean = false,
    val vitalsLine: String? = null,
    val lastAiText: String = "",
    /** The one line of hers on screen right now, while she is speaking it. */
    val spokenLine: String = "",
    /** Changes with every line, so the screen knows to fade rather than swap the text under her. */
    val spokenLineIndex: Int = 0,
    /** Everything Suraksha has said this conversation, to be read back afterwards. */
    val transcript: List<String> = emptyList(),
    val statusMessage: String = "Suraksha · watching quietly",
)

/**
 * Suraksha's side of the watch, owned by the process rather than by the activity.
 *
 * A fall happens when the watch is not being looked at: the wrist drops, Wear OS returns to the
 * face and destroys the activity. Everything that has to survive that — fall detection, the
 * spoken question, her recorded answer, and the reminders Suraksha speaks first — lives here and is
 * kept alive by [SurakshaWatchService].
 *
 * Every Context held here is the application context, which lives as long as the process does, so
 * keeping it in this singleton is not a leak.
 */
@SuppressLint("StaticFieldLeak")
object SurakshaBrain {
    private const val TAG = "SurakshaBrain"

    /**
     * Her answers per conversation. Suraksha ends a conversation itself (the server sends
     * listen=false); this is only the backstop for a stuck mic.
     */
    private const val MAX_TURNS = 3
    private const val LISTEN_MS = 6_000L

    /** After a fall, fall detection stays off while she is still being talked to. */
    const val FALL_REARM_MS = 60_000L

    /** How often the watch asks whether Suraksha has something to say (a reminder, a check-in). */
    private const val POLL_MS = 60_000L

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val _state = MutableStateFlow(SurakshaState())
    val state: StateFlow<SurakshaState> = _state.asStateFlow()

    private lateinit var appContext: Context
    private lateinit var audio: AudioBridge
    private lateinit var http: SurakshaHttp
    private lateinit var vitals: VitalsCollector
    private lateinit var fallDetector: FallDetector
    private lateinit var wakeDetector: WakeDetector
    private var wifiLock: WifiManager.WifiLock? = null
    private var cpuLock: PowerManager.WakeLock? = null

    private var turnJob: Job? = null
    private var listenJob: Job? = null
    private var linesJob: Job? = null
    private var vitalsJob: Job? = null
    private var pollJob: Job? = null
    private var turnsLeft = 0

    /** How many answers she has given in this conversation; Suraksha counts the turns with it. */
    private var turnsUsed = 0
    private var rearmDelayMs = 0L

    /** The proactive message her next answer replies to, if this conversation began with one. */
    private var replyTo: String? = null

    /** Messages that arrived while she was already talking to Suraksha; spoken one after another. */
    private val waiting = ArrayDeque<JSONObject>()
    private var started = false

    /** Set by the service so a fall can raise the red screen while the app is closed. */
    @Volatile
    var onFallAlert: (() -> Unit)? = null

    fun start(context: Context) {
        if (started) return
        started = true
        appContext = context.applicationContext
        audio = AudioBridge(appContext)
        http = SurakshaHttp()
        vitals = VitalsCollector(appContext)
        fallDetector = FallDetector(appContext) { scope.launch { onFall() } }
        wakeDetector = WakeDetector(appContext) {
            scope.launch(Dispatchers.IO) { http.postWatch("wake") }
            _state.update { it.copy(statusMessage = "Good morning — first movement") }
        }
        val wifi = appContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        wifiLock = wifi.createWifiLock(WifiManager.WIFI_MODE_FULL_LOW_LATENCY, "suraksha:voice")
        cpuLock = (appContext.getSystemService(Context.POWER_SERVICE) as PowerManager)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "suraksha:voice")
        fallDetector.start()
        wakeDetector.start()
        pollJob = scope.launch { pollForever() }
        Log.i(TAG, "Suraksha is watching (fall detection, voice and reminders run without the screen)")
    }

    fun stop() {
        if (!started) return
        started = false
        pollJob?.cancel()
        listenJob?.cancel()
        turnJob?.cancel()
        vitalsJob?.cancel()
        fallDetector.stop()
        wakeDetector.stop()
        holdRadio(false)
        if (_state.value.recording) audio.stopRecordingToWavBase64()
        waiting.clear()
        _state.update { SurakshaState() }
    }

    /**
     * The check-in she starts herself: Suraksha speaks first on the watch, then listens. It is the
     * same companion agent as the tablet, so the conversation continues in one place.
     */
    fun checkIn() {
        if (_state.value.surakshaLive) return
        beginConversation(statusMessage = "Calling Suraksha…")
        measureVitals()
        turnJob?.cancel()
        turnJob = scope.launch { turn(null) }
    }

    /** "Send now" — she has finished speaking before the mic times out. */
    fun sendNow() {
        if (_state.value.surakshaLive) send()
    }

    fun imOkay() {
        scope.launch(Dispatchers.IO) { http.imOkay() }
        if (_state.value.surakshaLive || _state.value.fallAlert) {
            // She answered by tapping instead of speaking; that ends the conversation too.
            end("I'm okay — Suraksha notified", clearAlarm = true)
        } else {
            _state.update { it.copy(statusMessage = "I'm okay — Suraksha notified") }
        }
    }

    /** Manual trigger for demonstrations, identical to what the accelerometer fires. */
    fun triggerFall() {
        scope.launch { onFall() }
    }

    private fun beginConversation(statusMessage: String) {
        fallDetector.disarm()
        turnsLeft = MAX_TURNS
        turnsUsed = 0
        rearmDelayMs = 0L
        holdRadio(true)
        _state.update {
            it.copy(
                surakshaLive = true,
                fallArmed = false,
                lastAiText = "",
                spokenLine = "",
                transcript = emptyList(),
                statusMessage = statusMessage,
            )
        }
    }

    private suspend fun onFall() {
        fallDetector.disarm()
        listenJob?.cancel()
        turnJob?.cancel()
        replyTo = null
        waiting.clear()
        if (_state.value.recording) {
            withContext(Dispatchers.IO) { audio.stopRecordingToWavBase64() }
        }
        // Red alarm face the instant the impact lands, before the network is even touched.
        _state.update {
            it.copy(
                recording = false,
                fallArmed = false,
                fallAlert = true,
                lastAiText = "",
                spokenLine = "",
                transcript = emptyList(),
                statusMessage = "Fall detected…",
            )
        }
        onFallAlert?.invoke()
        holdRadio(true)
        // Tell Suraksha straight away: it asks her first — here on her wrist — and involves family
        // only if she cannot answer.
        val body = withContext(Dispatchers.IO) { http.postWatch("fall") }
        rearmDelayMs = FALL_REARM_MS
        if (body != null && body.optString("say").isNotBlank()) {
            turnsLeft = MAX_TURNS
            turnsUsed = 0
            _state.update { it.copy(surakshaLive = true) }
            speakAndThenListen(body)
        } else {
            // Suraksha has been told and is asking her on the tablet; hold the detector off a while.
            end("Couldn't reach Suraksha — tap Talk")
        }
    }

    // ---- Suraksha speaks first -------------------------------------------------------------------

    private suspend fun pollForever() {
        while (scope.isActive && started) {
            delay(POLL_MS)
            if (_state.value.surakshaLive || _state.value.fallAlert) continue
            val messages = withContext(Dispatchers.IO) { http.watchPending() }
            waiting.addAll(messages)
            presentNextWaiting()
        }
    }

    /** One proactive message: buzz, say it, and listen if Suraksha is waiting for her answer. */
    private fun presentNextWaiting() {
        if (_state.value.surakshaLive || _state.value.fallAlert) return
        val message = waiting.removeFirstOrNull() ?: return
        beginConversation(statusMessage = "Suraksha has something to say")
        buzz()
        replyTo = message.optString("msg_id").takeIf { message.optBoolean("listen", false) && it.isNotBlank() }
        turnJob?.cancel()
        turnJob = scope.launch { speakAndThenListen(message) }
    }

    private fun buzz() {
        try {
            val vibrator = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                (appContext.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as VibratorManager).defaultVibrator
            } else {
                @Suppress("DEPRECATION") appContext.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
            }
            vibrator.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 180, 120, 180), -1))
        } catch (e: Exception) {
            Log.w(TAG, "Could not vibrate", e)
        }
    }

    // ---- a conversation ----------------------------------------------------------------------------

    /** One round trip: her words up, Suraksha's words back, spoken on her wrist. */
    private suspend fun turn(audioBase64: String?) {
        if (audioBase64 != null) turnsUsed += 1
        val answering = replyTo
        replyTo = null
        val body = withContext(Dispatchers.IO) { http.watchVoice(audioBase64, turnsUsed, answering) }
        if (body == null) {
            end("Couldn't reach Suraksha — try again")
            return
        }
        speakAndThenListen(body)
    }

    /** Speak what Suraksha said, then record her answer if Suraksha is waiting for one. */
    private suspend fun speakAndThenListen(body: JSONObject) {
        val say = body.optString("say").orEmpty()
        if (say.isNotBlank()) speak(say, body.optJSONObject("tts"))
        // Suraksha decides when the conversation is over; turnsLeft only catches a turn that never
        // reached her (no network, no mic), so the watch cannot listen forever on its own.
        if (body.optBoolean("listen", false) && turnsLeft > 0) {
            listen()
        } else if (_state.value.fallAlert) {
            // She has been told who is being reached. The watch stops asking; the phones take over.
            end("Getting help…")
        } else {
            end("Done")
        }
    }

    /**
     * Say one thing, with her words appearing a line at a time as she says them.
     *
     * The whole reply is kept in [SurakshaState.transcript] so she can read it back afterwards if
     * she did not catch it — on a wrist, at her age, that is the difference between a voice
     * assistant and one that is any use.
     */
    private suspend fun speak(say: String, tts: JSONObject?) {
        val lines = SpokenLines.split(say)
        _state.update {
            it.copy(
                lastAiText = say,
                transcript = it.transcript + say,
                spokenLine = lines.firstOrNull().orEmpty(),
                spokenLineIndex = it.spokenLineIndex + 1,
                statusMessage = "Suraksha is speaking…",
            )
        }
        val clip = tts?.optString("audio_base64").orEmpty()
        if (clip.isBlank()) {
            // No voice: the lines still run, paced as if she were speaking them.
            revealLines(lines, 0)
            return
        }
        linesJob?.cancel()
        try {
            val mime = tts?.optString("mime_type", "audio/mpeg") ?: "audio/mpeg"
            audio.playBase64(clip, mime) { durationMs ->
                linesJob = scope.launch { revealLines(lines, durationMs) }
            }
        } catch (e: Exception) {
            // Her words are on screen either way; don't lose the turn over the speaker.
            Log.w(TAG, "TTS playback failed", e)
            _state.update { it.copy(statusMessage = "Voice failed — raise watch volume") }
            revealLines(lines, 0)
        } finally {
            linesJob?.cancel()
            linesJob = null
        }
    }

    /** Hold each line for its share of the clip, then clear the last one as the voice stops. */
    private suspend fun revealLines(lines: List<String>, clipMs: Int) {
        val timings = SpokenLines.timings(lines, clipMs)
        for ((index, line) in lines.withIndex()) {
            if (index > 0) {
                _state.update { it.copy(spokenLine = line, spokenLineIndex = it.spokenLineIndex + 1) }
            }
            delay(timings[index])
        }
        _state.update { it.copy(spokenLine = "") }
    }

    private fun listen() {
        turnsLeft -= 1
        if (!audio.startRecording()) {
            end("Mic unavailable")
            return
        }
        _state.update { it.copy(recording = true, statusMessage = "Your turn — speak…") }
        listenJob?.cancel()
        listenJob = scope.launch {
            delay(LISTEN_MS)
            if (_state.value.recording) send()
        }
    }

    private fun send() {
        listenJob?.cancel()
        listenJob = null
        if (!_state.value.recording) return
        _state.update { it.copy(recording = false, statusMessage = "Sending…") }
        turnJob?.cancel()
        turnJob = scope.launch {
            val clip = withContext(Dispatchers.IO) { audio.stopRecordingToWavBase64() }
            if (clip == null) {
                if (turnsLeft > 0) {
                    _state.update { it.copy(statusMessage = "Didn't catch that — speak again") }
                    listen()
                } else {
                    end("Didn't catch that")
                }
                return@launch
            }
            _state.update { it.copy(statusMessage = "Thinking…") }
            turn(clip)
        }
    }

    /**
     * End the conversation. After a fall the red face and the disarmed detector outlive it: the
     * family escalation may still be running, so the watch does not go quiet until she is okay or
     * the cooldown passes. Anything Suraksha queued while she was talking is said next.
     */
    private fun end(message: String, clearAlarm: Boolean = rearmDelayMs == 0L) {
        holdRadio(false)
        listenJob?.cancel()
        listenJob = null
        linesJob?.cancel()
        linesJob = null
        turnsLeft = 0
        replyTo = null
        if (_state.value.recording) {
            audio.stopRecordingToWavBase64()
        }
        _state.update {
            it.copy(
                surakshaLive = false,
                recording = false,
                spokenLine = "",
                fallAlert = if (clearAlarm) false else it.fallAlert,
                statusMessage = message,
            )
        }
        val rearmAfterMs = rearmDelayMs
        rearmDelayMs = 0L
        scope.launch {
            if (rearmAfterMs > 0) delay(rearmAfterMs)
            fallDetector.rearm()
            _state.update {
                if (it.surakshaLive) it
                else it.copy(fallArmed = true, fallAlert = false, statusMessage = idleStatus())
            }
            presentNextWaiting()
        }
    }

    private fun idleStatus(): String = "Suraksha · watching quietly"

    /** HR / SpO2 / steps, measured alongside the check-in. */
    private fun measureVitals() {
        vitalsJob?.cancel()
        _state.update { it.copy(measuringVitals = true, vitalsLine = null) }
        vitalsJob = scope.launch {
            val raw = try {
                withContext(Dispatchers.Default) { vitals.collect() }
            } catch (_: Exception) {
                WatchVitals()
            }
            val line = raw.statusLine()
            _state.update {
                it.copy(
                    measuringVitals = false,
                    vitalsLine = line,
                    statusMessage = if (it.recording || it.surakshaLive) it.statusMessage else line,
                )
            }
            // Suraksha only ever receives real readings (never a filled-in value).
            withContext(Dispatchers.IO) {
                http.postWatch("activity", steps = raw.steps?.toInt(), heartRate = raw.restingHr?.toInt())
            }
        }
    }

    /**
     * A voice turn uploads a quarter of a megabyte. Wear OS parks the radio and the CPU the moment
     * the wrist drops, which strands the upload, so a conversation holds both while it runs.
     */
    private fun holdRadio(hold: Boolean) {
        try {
            if (hold) {
                cpuLock?.takeIf { !it.isHeld }?.acquire(3 * 60_000L)
                wifiLock?.takeIf { !it.isHeld }?.acquire()
            } else {
                cpuLock?.takeIf { it.isHeld }?.release()
                wifiLock?.takeIf { it.isHeld }?.release()
            }
        } catch (_: Exception) {
            // A missing lock must never stop her from talking.
        }
    }
}
