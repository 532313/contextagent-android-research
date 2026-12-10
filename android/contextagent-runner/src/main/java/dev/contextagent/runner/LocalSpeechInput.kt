package dev.contextagent.runner

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import java.util.Locale

/** Push-to-talk only; never fall back to the system's potentially remote recognizer. */
class LocalSpeechInput(private val context:Context) {
    private val offline=VoskSpeechInput(context)
    private var recognizer:SpeechRecognizer?=null
    private val handler=Handler(Looper.getMainLooper())
    private var failure:((String)->Unit)?=null
    private val timeout=Runnable { finishError("这次没有识别到完整内容，请再试一次。") }
    fun available()=offline.available() || SpeechRecognizer.isOnDeviceRecognitionAvailable(context)
    fun engine()=if(offline.available())"Vosk中文 / 本机CPU" else if(available())"系统本机识别" else "未安装"
    fun decodeFixture()=offline.decodeFixture()
    fun close() {cancel();offline.close()}
    fun start(onText:(String)->Unit,onError:(String)->Unit) {
        cancel()
        if(offline.available()){offline.start(onText,onError);return}
        if(!available()){onError("这台手机尚未提供可用的离线语音识别。");return}
        failure=onError
        try {
            val speech=SpeechRecognizer.createOnDeviceSpeechRecognizer(context);recognizer=speech
            speech.setRecognitionListener(object:RecognitionListener {
                override fun onReadyForSpeech(params:Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB:Float) {}
                override fun onBufferReceived(buffer:ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onError(error:Int) { if(recognizer!==speech)return;finishError(when(error) {
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS->"需要麦克风权限才能添加声音。"
                    SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED,SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE->"当前语言的离线语音尚未准备好。"
                    else->"这次离线识别没有完成，请再试一次。"
                }) }
                override fun onResults(results:Bundle?) {
                    if(recognizer!==speech)return
                    val text=results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty().trim()
                    closeSystem()
                    if(text.isNotBlank())onText(text) else onError("没有识别到内容，请再试一次。")
                }
                override fun onPartialResults(partialResults:Bundle?) {}
                override fun onEvent(eventType:Int,params:Bundle?) {}
            })
            handler.postDelayed(timeout,30_000)
            speech.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE,Locale.getDefault().toLanguageTag())
                .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE,true).putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS,false))
        } catch(_:Exception){finishError("本机离线语音暂时不可用。")}
    }
    private fun finishError(message:String) { val callback=failure;closeSystem();callback?.invoke(message) }
    private fun closeSystem() { handler.removeCallbacks(timeout);failure=null;val old=recognizer;recognizer=null;old?.destroy() }
    fun cancel() {offline.cancel();val old=recognizer;recognizer=null;failure=null;handler.removeCallbacks(timeout);old?.cancel();old?.destroy() }
}
