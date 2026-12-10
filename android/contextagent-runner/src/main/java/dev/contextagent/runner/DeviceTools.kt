package dev.contextagent.runner

import android.Manifest
import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.BatteryManager
import android.os.Debug
import android.os.PowerManager
import android.provider.CalendarContract
import org.json.JSONArray
import org.json.JSONObject
import java.time.ZonedDateTime

class DeviceTools(private val context:Context) {
    /**
     * Encyclopedia lookup over the Wikimedia REST API.
     *
     * The API host is api.wikimedia.org rather than en.wikipedia.org: on some
     * networks the latter is unreachable while the API host is reachable.
     * This API returns a search excerpt, not the old introduction extract.
     * Hostname verification and timeouts remain enabled.
     */
    private fun wikipedia(query:String):JSONObject {
        require(query.isNotBlank() && query.length<=300){"Invalid encyclopedia query"}
        val connection=java.net.URL(wikipediaSearchUrl(query)).openConnection() as java.net.HttpURLConnection
        connection.connectTimeout=12000;connection.readTimeout=12000
        connection.setRequestProperty("User-Agent","ContextAgent/0.25 (Android read-only research)")
        connection.setRequestProperty("Accept","application/json")
        try {
            check(connection.responseCode==200){"Encyclopedia HTTP ${connection.responseCode}"}
            val page=parseWikipediaPayload(connection.inputStream.bufferedReader().use { it.readText() })
            return JSONObject().put("status","ok").put("title",page.getString("title"))
                .put("text",page.getString("text")).put("truncated",page.getBoolean("truncated"))
                .put("content_kind","search_description_and_excerpt")
                .put("source","https://en.wikipedia.org/?curid=${page.getLong("id")}")
                .put("retrieved_at",ZonedDateTime.now().toString()).put("transport","Android HTTPS api.wikimedia.org")
        } finally { connection.disconnect() }
    }

    companion object {
        /** Pure helper so the request shape can be unit tested off-device. */
        fun wikipediaSearchUrl(query:String):String {
            require(query.isNotBlank() && query.length<=300){"Invalid encyclopedia query"}
            val encoded=java.net.URLEncoder.encode(query,"UTF-8")
            return "https://api.wikimedia.org/core/v1/wikipedia/en/search/page?q=$encoded&limit=1"
        }

        /** Pure helper so the response shape can be unit tested off-device. */
        fun parseWikipediaPayload(payload:String):JSONObject {
            val pages=JSONObject(payload).getJSONArray("pages")
            check(pages.length()>0){"No encyclopedia result"}
            val page=pages.getJSONObject(0)
            val extract=listOf(page.optString("description").trim(),
                page.optString("excerpt").replace(Regex("<[^>]*>"),"").trim())
                .filter { it.isNotBlank() }.joinToString(". ")
            check(extract.isNotBlank()){"No encyclopedia extract"}
            return JSONObject().put("title",page.getString("title")).put("id",page.getLong("id"))
                .put("text",extract.take(600)).put("truncated",extract.length>600)
        }
    }
    fun readOnlyTool(payload:String):String {
        val call=JSONObject(payload)
        val result=when(call.getString("name")) {
            "wikipedia_search" -> wikipedia(call.getJSONObject("parameters").getString("query"))
            "get_current_datetime" -> JSONObject().put("status","ok").put("datetime",ZonedDateTime.now().toString()).put("source","Android system clock")
            "check_agenda_time_conflict" -> {
                if(context.checkSelfPermission(Manifest.permission.READ_CALENDAR)!=PackageManager.PERMISSION_GRANTED)
                    JSONObject().put("status","error").put("error","calendar_permission_required").put("source","Android CalendarContract")
                else {
                    val begin=System.currentTimeMillis();val end=begin+24*60*60*1000L
                    val windows=JSONArray()
                    (CalendarContract.Instances.query(context.contentResolver,
                        arrayOf(CalendarContract.Instances.BEGIN,CalendarContract.Instances.END),begin,end) ?: error("Calendar provider unavailable")).use { cursor ->
                        while(cursor.moveToNext() && windows.length()<12) windows.put(JSONObject().put("start_ms",cursor.getLong(0)).put("end_ms",cursor.getLong(1)))
                    }
                    JSONObject().put("status","ok").put("busy_windows",windows).put("from_ms",begin).put("to_ms",end).put("source","Android CalendarContract; times only, no titles")
                }
            }
            else -> JSONObject().put("status","error").put("error","unsupported_read_only_tool")
        }
        return result.put("simulated",false).toString()
    }
    fun snapshot():String {
        val memory=ActivityManager.MemoryInfo();(context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(memory)
        val battery=context.getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        val intent=context.registerReceiver(null,IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val power=context.getSystemService(Context.POWER_SERVICE) as PowerManager
        fun intProperty(id:Int):Any {val value=battery.getIntProperty(id);return if(value==Int.MIN_VALUE) JSONObject.NULL else value}
        val energy=battery.getLongProperty(BatteryManager.BATTERY_PROPERTY_ENERGY_COUNTER)
        return JSONObject().put("wall_time_ms",System.currentTimeMillis()).put("process_pss_kb",Debug.getPss())
            .put("system_available_bytes",memory.availMem).put("thermal_status",power.currentThermalStatus)
            .put("battery_temperature_c",(intent?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE,0)?:0)/10.0)
            .put("battery_voltage_mv",intent?.getIntExtra(BatteryManager.EXTRA_VOLTAGE,0)).put("charging",intent?.getIntExtra(BatteryManager.EXTRA_PLUGGED,0)!=0)
            .put("current_now_api_raw",intProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW)).put("charge_counter_api_raw",intProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER))
            .put("whole_device_energy_nwh",if(energy<=0) JSONObject.NULL else energy)
            .put("energy_scope","whole device counter if exposed; not per-app/NPU energy").toString()
    }
}
