package dev.contextagent.runner

import android.app.Notification
import android.os.SystemClock
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification

class SelectedNotificationListener:NotificationListenerService() {
    override fun onNotificationPosted(sbn:StatusBarNotification) {
        val prefs=SignalRuntime.prefs(this)
        SignalRuntime.buffer.offerNotification(sbn.packageName,sbn.key,
            prefs.getBoolean("notification_context_enabled",false),SignalRuntime.foreground,
            prefs.getStringSet("notification_sources",emptySet()).orEmpty().toSet(),
            System.currentTimeMillis(),SystemClock.elapsedRealtime()) {
            val extras=sbn.notification.extras
            // No backlog scan, titles, participants, or extras from unselected sources.
            (extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?:extras.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty()
        }
    }
}
