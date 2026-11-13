package org.suraksha.wear.suraksha

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import org.suraksha.wear.MainActivity
import org.suraksha.wear.R

/**
 * Keeps Suraksha awake on the watch.
 *
 * A fall is exactly the moment the app is not on screen: the wrist drops, Wear OS returns to the
 * watch face and destroys the activity. This service holds [SurakshaBrain] in the foreground so the
 * accelerometer keeps running, Suraksha still asks her out loud, and her answer is still recorded —
 * and raises a full-screen notification so the red face comes up by itself.
 */
class SurakshaWatchService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createChannels()
        ServiceCompat.startForeground(
            this,
            ONGOING_ID,
            ongoingNotification(),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE,
        )
        SurakshaBrain.onFallAlert = { raiseFallScreen() }
        SurakshaBrain.start(applicationContext)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        SurakshaBrain.onFallAlert = null
        Log.i(TAG, "Suraksha watch service stopped")
        super.onDestroy()
    }

    /**
     * Bring the watch face up on a fall. A background app may not start an activity by itself, so
     * this goes through a full-screen notification, which Wear honours like an incoming call.
     */
    private fun raiseFallScreen() {
        val notification = Notification.Builder(this, FALL_CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Are you okay?")
            .setContentText("Suraksha is asking about a fall")
            .setCategory(Notification.CATEGORY_ALARM)
            .setOngoing(true)
            .setContentIntent(screenIntent())
            .setFullScreenIntent(screenIntent(), true)
            .build()
        try {
            NotificationManagerCompat.from(this).notify(FALL_ID, notification)
        } catch (e: SecurityException) {
            Log.w(TAG, "Cannot post the fall notification without POST_NOTIFICATIONS", e)
        }
        // If the app is still in front, this brings it forward straight away.
        try {
            startActivity(
                Intent(this, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT)
            )
        } catch (e: Exception) {
            Log.w(TAG, "Could not raise the watch face directly", e)
        }
    }

    private fun screenIntent(): PendingIntent = PendingIntent.getActivity(
        this,
        0,
        Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    private fun ongoingNotification(): Notification =
        Notification.Builder(this, ONGOING_CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(getString(R.string.app_name))
            .setContentText("Watching quietly")
            .setOngoing(true)
            .setContentIntent(screenIntent())
            .build()

    private fun createChannels() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.createNotificationChannel(
            NotificationChannel(ONGOING_CHANNEL, "Suraksha", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Suraksha is watching for falls and first movement"
                setShowBadge(false)
            }
        )
        manager.createNotificationChannel(
            NotificationChannel(FALL_CHANNEL, "Falls", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Suraksha asks about a possible fall"
            }
        )
    }

    companion object {
        private const val TAG = "SurakshaService"
        private const val ONGOING_CHANNEL = "suraksha_watching"
        private const val FALL_CHANNEL = "suraksha_fall"
        private const val ONGOING_ID = 41
        private const val FALL_ID = 42

        /** Safe to call repeatedly; Android keeps one instance. */
        fun start(context: Context) {
            context.startForegroundService(Intent(context, SurakshaWatchService::class.java))
        }

        fun clearFallScreen(context: Context) {
            NotificationManagerCompat.from(context).cancel(FALL_ID)
        }
    }
}
