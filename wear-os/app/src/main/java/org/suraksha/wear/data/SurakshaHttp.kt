package org.suraksha.wear.data

import android.util.Log
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import org.suraksha.wear.BuildConfig
import java.util.concurrent.TimeUnit

/**
 * HTTP client for the Suraksha API. The watch authenticates with a device key (stored in Secrets
 * Manager on the server, `suraksha.deviceKey` in local.properties here).
 *
 * Every call returns the response body, because Suraksha answers on the wrist: a fall comes back with
 * the question to speak, a voice turn comes back with her reply and its audio, and a poll comes back
 * with whatever Suraksha wants to say first (a reminder, a medicine check, a check-in).
 */
class SurakshaHttp(
    private val origin: String = BuildConfig.SURAKSHA_API,
    private val deviceKey: String = BuildConfig.SURAKSHA_DEVICE_KEY,
) {
    private val tag = "SurakshaHttp"
    private val http = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build()

    /**
     * A voice turn uploads ~250 KB and is transcribed, answered and spoken server-side, so it
     * needs longer. HTTP/1.1 because an HTTP/2 stream on the watch's radio has been seen to stall
     * after the body is written and then never deliver response headers.
     */
    private val voiceHttp = http.newBuilder()
        .protocols(listOf(Protocol.HTTP_1_1))
        .writeTimeout(45, TimeUnit.SECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .callTimeout(75, TimeUnit.SECONDS)
        .build()

    /** kind: wake | activity | fall | im_okay. Null readings are omitted rather than sent as zero. */
    fun postWatch(kind: String, steps: Int? = null, heartRate: Int? = null): JSONObject? {
        val json = JSONObject().put("kind", kind)
        steps?.takeIf { it > 0 }?.let { json.put("steps", it) }
        heartRate?.takeIf { it in 20..250 }?.let { json.put("heart_rate", it) }
        return post("/suraksha/watch", json.toString(), http)
    }

    /**
     * One turn of a conversation held on the watch. Null audio opens a check-in: Suraksha speaks
     * first. [replyTo] is the proactive message she is answering, so her "haan, le li" is read as
     * the answer to "did you take your BP tablet?".
     */
    fun watchVoice(audioBase64: String?, turn: Int = 0, replyTo: String? = null): JSONObject? {
        val json = JSONObject()
            .put("audio_base64", audioBase64 ?: "")
            .put("mime_type", "audio/wav")
            .put("turn", turn) // Suraksha caps the conversation by this, not the watch
        replyTo?.let { json.put("reply_to", it) }
        return post("/suraksha/watch/voice", json.toString(), voiceHttp)
    }

    /** What Suraksha wants to say on her wrist right now. Each message is handed out once. */
    fun watchPending(): List<JSONObject> {
        val body = get("/suraksha/watch/pending", voiceHttp) ?: return emptyList()
        val messages = body.optJSONArray("messages") ?: return emptyList()
        return (0 until messages.length()).mapNotNull { messages.optJSONObject(it) }
    }

    fun imOkay(): Boolean = postWatch("im_okay") != null

    private fun post(path: String, json: String, client: OkHttpClient): JSONObject? =
        execute(path, client) { it.post(json.toRequestBody("application/json".toMediaType())) }

    private fun get(path: String, client: OkHttpClient): JSONObject? = execute(path, client) { it.get() }

    /**
     * Two attempts when the request never reached Suraksha (an exception); a reply with an HTTP
     * error is returned as null straight away, because repeating it would not change the answer.
     */
    private fun execute(path: String, client: OkHttpClient, method: (Request.Builder) -> Request.Builder): JSONObject? {
        repeat(2) { attempt ->
            try {
                val req = method(
                    Request.Builder()
                        .url(origin.trimEnd('/') + path)
                        .header("X-Suraksha-Device-Key", deviceKey)
                ).build()
                client.newCall(req).execute().use { res ->
                    val raw = res.body?.string().orEmpty()
                    if (!res.isSuccessful) {
                        Log.w(tag, "$path failed: HTTP ${res.code}")
                        return null
                    }
                    return try {
                        JSONObject(raw)
                    } catch (_: Exception) {
                        JSONObject()
                    }
                }
            } catch (e: Exception) {
                Log.w(tag, "$path attempt ${attempt + 1} failed", e)
            }
        }
        return null
    }
}
