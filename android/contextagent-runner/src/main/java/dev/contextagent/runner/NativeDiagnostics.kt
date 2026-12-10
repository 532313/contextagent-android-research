package dev.contextagent.runner

import android.content.Context
import com.sun.jna.Callback
import com.sun.jna.Library
import com.sun.jna.Native
import com.sun.jna.Pointer
import org.json.JSONObject
import java.io.BufferedWriter
import java.io.File

// Exact v0.4.0 C ABI: typedef void(*geniex_log_callback)(geniex_LogLevel,const char*);
interface GenieXLogCallback:Callback {fun invoke(level:Int,message:Pointer?)}
interface GenieXLogApi:Library {fun geniex_set_log(callback:GenieXLogCallback):Int}

/** Opt-in task diagnostics through the supported SDK callback, independent of logcat. */
object NativeDiagnostics {
    private var writer:BufferedWriter?=null
    private var lines=0
    private var api:GenieXLogApi?=null
    // Process-lifetime strong reference: native code may retain the callback after a run ends.
    private val callback=object:GenieXLogCallback {
        override fun invoke(level:Int,message:Pointer?) {
            synchronized(this@NativeDiagnostics) {
                if(writer==null || lines>=4000)return
                runCatching {
                    val text=message?.getString(0,"UTF-8").orEmpty()
                    if(NativeLogPolicy.keep(text))write(JSONObject().put("level",level).put("message",text.take(6000)))
                }
            }
        }
    }
    @Synchronized fun begin(file:File) {
        end();writer=file.bufferedWriter(Charsets.UTF_8);lines=0
        write(JSONObject().put("event","diagnostics_begin").put("scope","backend facts only; prompts and replies excluded"))
    }
    @Synchronized fun attach(context:Context,phase:String) {
        if(writer==null)return
        try {
            val library=File(context.applicationInfo.nativeLibraryDir,"libgeniex.so")
            check(library.isFile){"SDK library not found"}
            if(api==null)api=Native.load(library.absolutePath,GenieXLogApi::class.java)
            val code=api!!.geniex_set_log(callback)
            write(JSONObject().put("event","native_log_attach").put("phase",phase).put("return_code",code))
        } catch(t:Throwable) {
            write(JSONObject().put("event","native_log_unavailable").put("phase",phase).put("type",t.javaClass.simpleName))
        }
    }
    private fun write(value:JSONObject) {
        val output=writer?:return
        output.write(value.put("at_elapsed_ms",android.os.SystemClock.elapsedRealtime()).toString());output.newLine();output.flush();lines++
    }
    @Synchronized fun end() {runCatching {writer?.close()};writer=null}
}
