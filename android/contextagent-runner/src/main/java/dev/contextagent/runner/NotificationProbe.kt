package dev.contextagent.runner

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.ComponentName
import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONObject

/** Fixed, local synthetic fixture only; never grants access or selects sources. */
class NotificationProbe(private val context:Context) {
    companion object {
        const val BODY="测试场景：我正在阅读，请不要打扰。"
        private const val CHANNEL="contextagent-local-test"
        private const val ID=19001
    }
    private val manager get()=context.getSystemService(NotificationManager::class.java)
    private fun requireDebug() {
        check(context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0)
    }
    fun snapshot():JSONObject {
        requireDebug()
        val rows=SignalRuntime.records()
        val counts=JSONObject()
        var fixture=false
        for(i in 0 until rows.length()) {
            val row=rows.getJSONObject(i);val source=row.getString("source")
            counts.put(source,counts.optInt(source)+1)
            // Inspect text only for our own synthetic notification source.
            if(source=="notification" && row.getString("origin")==context.packageName)
                fixture=fixture || row.getString("text")==BODY
        }
        val prefs=SignalRuntime.prefs(context)
        return JSONObject().put("status","ok").put("check","signal_snapshot")
            .put("total",rows.length()).put("source_counts",counts)
            .put("own_fixture_present",fixture).put("receiver_foreground",SignalRuntime.foreground)
            .put("own_source_selected",context.packageName in prefs.getStringSet("notification_sources",emptySet()).orEmpty())
            .put("notification_access_granted",manager.isNotificationListenerAccessGranted(ComponentName(context,SelectedNotificationListener::class.java)))
            .put("notifications_enabled",manager.areNotificationsEnabled())
    }
    fun post():JSONObject {
        requireDebug()
        if(Build.VERSION.SDK_INT>=33 && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)
            return JSONObject().put("status","permission_required").put("required_permission","POST_NOTIFICATIONS").put("notification_posted",false)
        if(!manager.areNotificationsEnabled())
            return JSONObject().put("status","permission_required").put("error","Notifications disabled").put("notification_posted",false)
        manager.createNotificationChannel(NotificationChannel(CHANNEL,"本机合成测试",NotificationManager.IMPORTANCE_LOW))
        manager.notify(ID,Notification.Builder(context,CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle("ContextAgent 合成测试")
            .setContentText(BODY).setLocalOnly(true).setTimeoutAfter(30_000)
            .setCategory(Notification.CATEGORY_STATUS).setVisibility(Notification.VISIBILITY_PRIVATE).build())
        return JSONObject().put("status","ok").put("check","notification_fixture")
            .put("notification_posted",true).put("delivery_confirmed",false)
            .put("receiver_foreground_when_posted",SignalRuntime.foreground)
            .put("note","Posting is not evidence of listener delivery; inspect a subsequent signal snapshot.")
    }
    fun clean():JSONObject {
        requireDebug();manager.cancel(ID)
        SignalRuntime.buffer.clear("notification",context.packageName)
        return snapshot().put("check","notification_cleanup")
    }
}
