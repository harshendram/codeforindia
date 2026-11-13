package org.suraksha.wear.health

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.util.Log
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Accelerometer fall detector for the Galaxy Watch.
 *
 * A fall has three parts, and all three are required — an impact on its own is a hand meeting a
 * table, not a person meeting the floor:
 *  1) either weightlessness (a real drop) or a very hard impact after a genuinely still arm,
 *  2) the impact itself, and
 *  3) **stillness afterwards** — the watch stays where it landed. This last part is what tells a
 *     fall apart from ordinary wrist movement, which keeps moving through the spike and past it.
 *
 * This runs from SurakshaWatchService, so it is armed all day on a moving wrist. Every threshold here
 * is a false alarm the family would have been called about.
 */
class FallDetector(
    context: Context,
    private val onFallDetected: () -> Unit,
) : SensorEventListener {

    private val sensorManager =
        context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val accelerometer: Sensor? =
        sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)

    private val tag = "SurakshaFall"

    @Volatile
    private var armed = true

    private var freeFallStartedAt = 0L
    private var inFreeFall = false
    private var lastImpactAt = 0L
    private var stillSince = 0L
    private var lastTriggerAt = 0L

    /** While > 0 a candidate impact is waiting to be confirmed by what happens next. */
    private var confirmingSince = 0L
    private var confirmWindowMs = 0L
    private var confirmTolerance = 0f
    private var confirmWorstMotion = 0f
    private var confirmReason = ""

    fun start() {
        val sensor = accelerometer
        if (sensor == null) {
            Log.e(tag, "No accelerometer on this device")
            return
        }
        sensorManager.registerListener(
            this,
            sensor,
            SensorManager.SENSOR_DELAY_GAME,
        )
        Log.i(tag, "Accelerometer fall detection armed")
    }

    fun stop() {
        sensorManager.unregisterListener(this)
        Log.i(tag, "Fall detection stopped")
    }

    /** Call after a session ends so another drop can fire again. */
    fun rearm() {
        armed = true
        resetCandidate()
        Log.i(tag, "Fall detection re-armed")
    }

    /** Disarm while a session is already running. */
    fun disarm() {
        armed = false
        resetCandidate()
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    override fun onSensorChanged(event: SensorEvent?) {
        if (!armed || event == null || event.sensor.type != Sensor.TYPE_ACCELEROMETER) {
            return
        }

        val now = System.currentTimeMillis()
        if (now - lastTriggerAt < COOLDOWN_MS) return

        val x = event.values[0]
        val y = event.values[1]
        val z = event.values[2]
        val mag = sqrt(x * x + y * y + z * z)
        // How far this sample is from simply lying in Earth's gravity.
        val motion = abs(mag - GRAVITY)

        // --- Did the watch come to rest where it landed? ---
        if (confirmingSince > 0L) {
            // The landing itself rings for a few hundred milliseconds. Let it ring out, or the
            // bounce off the floor reads as "still moving" and a real fall is thrown away.
            if (now - confirmingSince < SETTLE_DELAY_MS) return
            confirmWorstMotion = max(confirmWorstMotion, motion)
            if (now - confirmingSince >= confirmWindowMs) {
                if (confirmWorstMotion <= confirmTolerance) {
                    Log.i(tag, "$confirmReason, then came to rest (${"%.1f".format(confirmWorstMotion)} m/s²)")
                    fire(now)
                } else {
                    // The wrist kept moving: somebody put their arm down, they did not fall.
                    Log.i(tag, "Ignored $confirmReason: still moving (${"%.1f".format(confirmWorstMotion)} m/s²)")
                    resetCandidate()
                }
            }
            return
        }

        // --- Free-fall phase (weightlessness) ---
        if (mag < FREE_FALL_MAX_G) {
            if (!inFreeFall) {
                inFreeFall = true
                freeFallStartedAt = now
            }
        } else if (inFreeFall) {
            val freeFallMs = now - freeFallStartedAt
            inFreeFall = false
            if (freeFallMs >= FREE_FALL_MIN_MS && mag > IMPACT_AFTER_FALL_G) {
                // Weightlessness for this long and then an impact is a drop, full stop — no wrist
                // movement produces it, and the landing bounces far too hard to ask it to lie
                // still afterwards. This fires on its own evidence.
                Log.i(tag, "Fall pattern: freefall ${freeFallMs}ms → impact ${"%.1f".format(mag)} m/s²")
                fire(now)
                return
            }
        }

        // --- A hard landing with no clear free-fall (a slump, or the watch off the wrist) ---
        if (mag < STILL_MAX_G) {
            if (stillSince == 0L) stillSince = now
        } else if (mag > HARD_IMPACT_G) {
            val wasStillLongEnough =
                stillSince > 0L && (now - stillSince) >= STILL_BEFORE_IMPACT_MS
            val notDoubleBounce = now - lastImpactAt > 400L
            if (wasStillLongEnough && notDoubleBounce) {
                // Weaker evidence, so this one has to lie genuinely still afterwards.
                beginConfirm(
                    now,
                    "Hard impact after stillness: ${"%.1f".format(mag)} m/s²",
                    windowMs = IMPACT_SETTLE_MS,
                    tolerance = IMPACT_SETTLE_TOLERANCE,
                )
            }
            stillSince = 0L
            lastImpactAt = now
        } else {
            // Moving / waving — reset stillness window
            if (mag > MOVING_G) stillSince = 0L
        }
    }

    private fun beginConfirm(now: Long, reason: String, windowMs: Long, tolerance: Float) {
        confirmingSince = now
        confirmWindowMs = windowMs
        confirmTolerance = tolerance
        confirmWorstMotion = 0f
        confirmReason = reason
        inFreeFall = false
        stillSince = 0L
    }

    private fun resetCandidate() {
        confirmingSince = 0L
        confirmWorstMotion = 0f
        confirmReason = ""
        inFreeFall = false
        stillSince = 0L
    }

    private fun fire(now: Long) {
        lastTriggerAt = now
        armed = false
        resetCandidate()
        onFallDetected()
    }

    companion object {
        private const val COOLDOWN_MS = 20_000L
        private const val GRAVITY = 9.81f

        /**
         * Near weightlessness (Earth gravity ≈ 9.8). 120 ms of it is about a 7 cm drop: far more
         * than a wrist ever manages, and far less than a fall from standing.
         */
        private const val FREE_FALL_MAX_G = 3.0f
        private const val FREE_FALL_MIN_MS = 120L
        private const val IMPACT_AFTER_FALL_G = 20.0f

        /** Holding still on wrist / table before a drop. */
        private const val STILL_MAX_G = 11.0f
        private const val STILL_BEFORE_IMPACT_MS = 1_000L
        private const val MOVING_G = 13.0f

        /**
         * A landing with no free-fall needs about 3.5g. At the old 2g this fired on a brisk arm
         * swing, and a worn watch is never far from that.
         */
        private const val HARD_IMPACT_G = 34.0f

        /**
         * After a hard landing the watch settles where it fell; a moving wrist does not. The first
         * half second is the bounce, and is not measured.
         */
        private const val SETTLE_DELAY_MS = 500L
        private const val IMPACT_SETTLE_MS = 1_900L
        private const val IMPACT_SETTLE_TOLERANCE = 2.5f
    }
}
