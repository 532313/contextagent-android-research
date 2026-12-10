package dev.contextagent.runner

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer
import org.vosk.android.RecognitionListener
import org.vosk.android.SpeechService
import java.io.File
import java.util.concurrent.Executors

/** Explicit push-to-talk; no network, persistent audio, or background microphone. */
class VoskSpeechInput(private val context:Context) {
    private val handler=Handler(Looper.getMainLooper())
    private val loader=Executors.newSingleThreadExecutor()
    private var session=0L
    private var service:SpeechService?=null
    private var decoder:Recognizer?=null
    private var model:Model?=null
    private val modelDir get()=File(context.filesDir,"models/asr-cn")
    fun available()=File(modelDir,"am/final.mdl").isFile && File(modelDir,"conf/model.conf").isFile
    fun start(onText:(String)->Unit,onError:(String)->Unit) {
        cancel()
        if(context.checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED) {
            onError("需要麦克风权限才能添加声音。");return
        }
        if(!available()) {onError("中文离线语音模型尚未安装。");return}
        val token=session
        loader.execute {
            var loaded:Model?=null;var recognizer:Recognizer?=null
            try {
                loaded=Model(modelDir.absolutePath);recognizer=Recognizer(loaded,16_000f)
                val m=loaded;val r=recognizer
                handler.post {
                    if(token!=session) {r.close();m.close();return@post}
                    model=m;decoder=r
                    fun finish(raw:String?,error:String?=null) {
                        if(token!=session)return
                        val text=runCatching {JSONObject(raw?:"{}").optString("text").trim()}.getOrDefault("")
                        cancel()
                        if(text.isNotBlank())onText(text) else onError(error?:"没有识别到内容，请再试一次。")
                    }
                    try {
                        val s=SpeechService(r,16_000f);service=s
                        check(s.startListening(object:RecognitionListener {
                            override fun onPartialResult(hypothesis:String) {}
                            override fun onResult(hypothesis:String) {
                                if(token==session && runCatching {JSONObject(hypothesis).optString("text").isNotBlank()}.getOrDefault(false))finish(hypothesis)
                            }
                            override fun onFinalResult(hypothesis:String) {finish(hypothesis)}
                            override fun onError(exception:Exception) {finish(null,"这次离线识别没有完成，请再试一次。")}
                            override fun onTimeout() {if(token==session)finish(runCatching {r.finalResult}.getOrNull())}
                        },30_000)) {"Offline microphone service did not start"}
                    } catch(_:Exception) {finish(null,"本机麦克风暂时不可用。")}
                }
            } catch(_:Throwable) {
                runCatching {recognizer?.close()};runCatching {loaded?.close()}
                handler.post {if(token==session) {cancel();onError("中文离线语音模型未能加载，请检查安装。")}}
            }
        }
    }
    fun cancel() {
        session++
        val oldService=service;service=null
        runCatching {oldService?.cancel()};runCatching {oldService?.shutdown()}
        val oldDecoder=decoder;decoder=null;runCatching {oldDecoder?.close()}
        val oldModel=model;model=null;runCatching {oldModel?.close()}
    }
    fun close() {cancel();loader.shutdownNow()}
    /** Synthetic fixture only; bypasses the microphone and never adds a context signal. */
    fun decodeFixture():JSONObject {
        val fixture=File(context.filesDir,"contextagent/test-fixtures/asr-cn.pcm")
        require(available() && fixture.isFile && fixture.length() in 2..3_840_000 && fixture.length()%2==0L) {"Offline speech model or synthetic16kHz mono PCM fixture missing"}
        val text=mutableListOf<String>();val begin=System.nanoTime()
        Model(modelDir.absolutePath).use { model ->
            Recognizer(model,16_000f).use { decoder ->
                fixture.inputStream().use { input ->
                    val buffer=ByteArray(6400)
                    while(true) {val n=input.read(buffer);if(n<0)break
                        if(decoder.acceptWaveForm(buffer,n))text.add(JSONObject(decoder.result).optString("text"))
                    }
                }
                text.add(JSONObject(decoder.finalResult).optString("text"))
            }
        }
        val result=text.filter {it.isNotBlank()}.joinToString(" ").trim()
        check(result.isNotBlank()) {"Offline recognizer produced no text for the synthetic fixture"}
        return JSONObject().put("status","ok").put("text",result).put("backend","vosk-android0.3.75 / CPU")
            .put("sample_rate",16000).put("audio_source","synthetic fixture; microphone not opened")
            .put("wall_ms",(System.nanoTime()-begin)/1_000_000).put("audio_saved",false).put("context_signal_added",false)
    }
}
