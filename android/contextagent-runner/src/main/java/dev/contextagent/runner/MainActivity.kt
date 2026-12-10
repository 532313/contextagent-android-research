package dev.contextagent.runner

import android.app.Activity
import android.os.Bundle
import android.content.Intent
import android.view.WindowManager
import android.widget.*
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.geniex.sdk.GenieXSdk
import com.geniex.sdk.VlmWrapper
import com.geniex.sdk.bean.*
import kotlinx.coroutines.*
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private val worker = Executors.newSingleThreadExecutor()
    private val foregroundHandler=android.os.Handler(android.os.Looper.getMainLooper())
    private val contextGate=ContextCheckGate()
    private var foreground=false
    private var proactiveEnabled=false
    private var automaticRun=false
    private var proactiveSession=0L
    private val proactiveTick=object:Runnable {
        override fun run() {
            if(!foreground)return
            if(proactiveEnabled)checkForegroundContext()
            foregroundHandler.postDelayed(this,60_000)
        }
    }
    private lateinit var prompt: EditText
    private lateinit var models: Spinner
    private lateinit var compute: Spinner
    private lateinit var profiles: Spinner
    private lateinit var architectures: Spinner
    private lateinit var toolModes: Spinner
    private lateinit var fewshots: Spinner
    private lateinit var toolPolicies: Spinner
    private lateinit var personaModes: Spinner
    private lateinit var visionStyles: Spinner
    private lateinit var visualPolicies: Spinner
    private lateinit var localVisualScope:CheckBox
    private var personaOverride:String?=null
    private var visualPolicyOverride:String?=null
    private var suiteName="mobile_eval.json"
    private var threshold=3
    private val profileIds=arrayOf("aligned","optimized","baseline","sft")
    private var nextNativeDiagnostics=false
    private lateinit var answerView: TextView
    private lateinit var sendButton: Button
    private lateinit var preview: ImageView
    private lateinit var welcomeMark: ImageView
    private lateinit var welcomeSubtitle: TextView
    private lateinit var settingsPanel: LinearLayout
    private lateinit var engine:InferenceEngine
    private lateinit var deviceTools:DeviceTools
    private lateinit var localSpeech:LocalSpeechInput
    private var voiceDialog:android.app.AlertDialog?=null
    private var imagePath: String? = null
    @Volatile private var busy = false
    @Volatile private var stopRequested = false
    private val progressLock=Any()
    @Volatile private var progressFile:File?=null
    private val modelNames = arrayOf("Qwen3-VL-4B GGUF", "Qwen2.5-VL-7B QAIRT")

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        engine=InferenceEngine(this,log={log(it)},cancelled={stopRequested},progress={recordStage(it)});deviceTools=DeviceTools(this);localSpeech=LocalSpeechInput(this)
        val blue=android.graphics.Color.rgb(77,107,254)
        val ink=android.graphics.Color.rgb(31,35,41)
        fun dp(n:Int)=(n*resources.displayMetrics.density).toInt()
        fun rounded(color:Int,r:Int=18)=android.graphics.drawable.GradientDrawable().apply { setColor(color);cornerRadius=dp(r).toFloat() }
        fun label(value:String,size:Float=14f)=TextView(this).apply { text=value;textSize=size;setTextColor(ink);setPadding(dp(4),dp(8),dp(4),dp(8)) }
        fun action(value:String,primary:Boolean=false,fn:()->Unit)=Button(this).apply {
            text=value;isAllCaps=false;textSize=14f;minHeight=dp(44);minimumHeight=dp(44)
            background=rounded(if(primary)blue else 0xFFF3F5FA.toInt(),14);setTextColor(if(primary)android.graphics.Color.WHITE else ink)
            elevation=0f;stateListAnimator=null
            setOnClickListener { fn() }
        }
        window.statusBarColor=android.graphics.Color.WHITE
        window.navigationBarColor=android.graphics.Color.WHITE
        window.decorView.systemUiVisibility=android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or android.view.View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        val root=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;setPadding(dp(20),dp(6),dp(20),dp(12));setBackgroundColor(android.graphics.Color.WHITE) }
        val header=LinearLayout(this).apply { gravity=android.view.Gravity.CENTER_VERTICAL }
        val settings=action("☰") {}
        settings.contentDescription="打开设置"
        header.addView(settings,LinearLayout.LayoutParams(dp(48),dp(44)))
        header.addView(label("ContextAgent",19f).apply { gravity=android.view.Gravity.CENTER },LinearLayout.LayoutParams(0,dp(52),1f))
        header.addView(action("＋") { if(!busy){clearPerceptionCache();prompt.setText("");imagePath=null;preview.setImageDrawable(null);answerView.text="有什么可以帮你？";answerView.textSize=24f;answerView.gravity=android.view.Gravity.CENTER;welcomeMark.visibility=android.view.View.VISIBLE;welcomeSubtitle.visibility=android.view.View.VISIBLE} }.apply { contentDescription="清空当前对话" },LinearLayout.LayoutParams(dp(48),dp(44)))
        root.addView(header)
        val content=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL }
        val scroll=ScrollView(this).apply { isFillViewport=true;addView(content) }
        root.addView(scroll,LinearLayout.LayoutParams(-1,0,1f))
        val advanced=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;visibility=android.view.View.GONE;setPadding(dp(12),dp(8),dp(12),dp(12));background=rounded(0xFFF7F8FC.toInt()) }
        settingsPanel=advanced
        settings.setOnClickListener { advanced.visibility=if(advanced.visibility==android.view.View.GONE)android.view.View.VISIBLE else android.view.View.GONE }
        content.addView(advanced)
        advanced.addView(label("设置",17f))
        models=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,modelNames) };advanced.addView(models)
        toolModes=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("真实只读工具","模拟工具（评测）")) };advanced.addView(toolModes)
        advanced.addView(action("我的画像") {
            if(!busy) {
                val prefs=getSharedPreferences("assistant",MODE_PRIVATE)
                val editor=EditText(this).apply { hint="职业、偏好、近期目标（可选）";setText(prefs.getString("persona",""));minLines=4;maxLines=8;filters=arrayOf(android.text.InputFilter.LengthFilter(2000));setPadding(dp(18),dp(12),dp(18),dp(12)) }
                android.app.AlertDialog.Builder(this).setTitle("我的画像").setMessage("填写后将用于本机助手判断。你可以随时修改或清除。")
                    .setView(editor).setPositiveButton("保存") { _,_->prefs.edit().putString("persona",editor.text.toString()).apply() }
                    .setNeutralButton("清除") { _,_->prefs.edit().remove("persona").apply() }.setNegativeButton("取消",null).show()
            }
        })
        advanced.addView(action("日程访问权限") { requestPermissions(arrayOf(android.Manifest.permission.READ_CALENDAR),20) })
        advanced.addView(action("当前场景") {
            if(!busy) {
                val prefs=getSharedPreferences("assistant",MODE_PRIVATE)
                val editor=EditText(this).apply { hint="描述你正在做的事，无需提问";setText(prefs.getString("scene",""));minLines=3;filters=arrayOf(android.text.InputFilter.LengthFilter(2000)) }
                android.app.AlertDialog.Builder(this).setTitle("当前场景").setMessage("主动检查使用这段描述和当前选择的图片。场景变化时请更新。")
                    .setView(editor).setPositiveButton("保存") { _,_->prefs.edit().putString("scene",editor.text.toString()).apply() }
                    .setNeutralButton("清除") { _,_->prefs.edit().remove("scene").apply() }.setNegativeButton("取消",null).show()
            }
        })
        advanced.addView(action("声音与通知线索") { if(!busy)showSignalSettings() })
        advanced.addView(Switch(this).apply {
            text="前台主动建议";textSize=14f
            setOnCheckedChangeListener { _,enabled -> proactiveEnabled=enabled;proactiveSession++
                if(!enabled) { contextGate.reset();if(automaticRun)requestStop() }
            }
        })
        advanced.addView(label("停留此页时每分钟检查一次；相同场景不重复，建议间隔至少5分钟。",12f))
        val laboratory=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;visibility=android.view.View.GONE }
        advanced.addView(action("实验室") { laboratory.visibility=if(laboratory.visibility==android.view.View.GONE)android.view.View.VISIBLE else android.view.View.GONE })
        advanced.addView(laboratory)
        compute=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("gpu","cpu","npu")) };laboratory.addView(compute)
        models.onItemSelectedListener=object:AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent:AdapterView<*>?,view:android.view.View?,position:Int,id:Long) { compute.isEnabled=position==0 || (::profiles.isInitialized && profiles.selectedItemPosition==3);if(position==1)compute.setSelection(2) }
            override fun onNothingSelected(parent:AdapterView<*>?) {}
        }
        models.setSelection(1);compute.setSelection(2)
        profiles=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("智能助手（对齐版）","紧凑模式（0.8对照）","原仓库对照","SFT分工实验（需安装文本权重）")) };laboratory.addView(profiles)
        architectures=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("单模型","分工实验：7B视觉＋4B文本 NPU","SFT实验：7B视觉＋7B文本")) };laboratory.addView(architectures)
        fewshots=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("示例数：0","示例数：1","示例数：3","示例数：10")) };laboratory.addView(fewshots)
        profiles.onItemSelectedListener=object:AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent:AdapterView<*>?,view:android.view.View?,position:Int,id:Long) {
                compute.isEnabled=position==3 || models.selectedItemPosition==0
                if(position==3) {architectures.setSelection(2);fewshots.setSelection(0);models.setSelection(1)}
                else if(architectures.selectedItemPosition==2)architectures.setSelection(0)
                if(position!=3 && ::visualPolicies.isInitialized)visualPolicies.setSelection(0)
            }
            override fun onNothingSelected(parent:AdapterView<*>?) {}
        }
        toolPolicies=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("工具候选：按预算调整","工具候选：全集","工具候选：紧凑")) };laboratory.addView(toolPolicies)
        personaModes=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("使用画像","画像消融：不使用")) };laboratory.addView(personaModes)
        visionStyles=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("视觉摘要：简短","视觉摘要：动作与场景")) };laboratory.addView(visionStyles)
        visualPolicies=Spinner(this).apply { adapter=ArrayAdapter(this@MainActivity,android.R.layout.simple_spinner_dropdown_item,arrayOf("图像流程：先观察","SFT图像复用（10分钟内）")) };laboratory.addView(visualPolicies)
        localVisualScope=CheckBox(this).apply { text="SFT图像问答仅用本机视觉工具" };laboratory.addView(localVisualScope)
        fun button(value:String,fn:()->Unit) { laboratory.addView(action(value,false,fn),LinearLayout.LayoutParams(-1,dp(46)).apply { topMargin=dp(6) }) }
        button("检查图文模型") { launch("smoke") }
        button("原仓库样本 · 1条") { launch("batch",1) }
        button("原仓库样本 · 10条") { launch("batch",10) }
        button("有图 / 无图对照") { launch("compare") }
        button("视觉示例 · 5组") { launch("vision_suite") }
        button("固定评测 · 50条（模拟工具）") { launch("benchmark",50) }
        button("只读工具自检") { launch("tools_test") }
        button("测试通知发送权限") { if(android.os.Build.VERSION.SDK_INT>=33)requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS),22) }
        button("发送本机合成测试通知") { launch("notification_fixture") }
        button("导出运行记录") { startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply { type="application/zip";addCategory(Intent.CATEGORY_OPENABLE);putExtra(Intent.EXTRA_TITLE,"contextagent-runs.zip") },11) }
        button("停止 / 释放模型") { requestStop();if(!busy)worker.execute { engine.close();log("模型已释放") } }
        welcomeMark=ImageView(this).apply { setImageResource(R.mipmap.ic_launcher);background=rounded(blue,20);clipToOutline=true;contentDescription="ContextAgent" }
        content.addView(welcomeMark,LinearLayout.LayoutParams(dp(68),dp(68)).apply { gravity=android.view.Gravity.CENTER_HORIZONTAL;topMargin=dp(40);bottomMargin=dp(12) })
        answerView=label("有什么可以帮你？",24f).apply { gravity=android.view.Gravity.CENTER;setTextIsSelectable(true);setPadding(dp(8),dp(12),dp(8),dp(24)) };content.addView(answerView)
        welcomeSubtitle=label("图片理解 · 主动判断 · 本地工具",13f).apply { gravity=android.view.Gravity.CENTER;setTextColor(0xFF86909C.toInt()) };content.addView(welcomeSubtitle)
        preview=ImageView(this).apply { adjustViewBounds=true;maxHeight=dp(180) };content.addView(preview)
        val composer=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;setPadding(dp(14),dp(6),dp(14),dp(10));background=rounded(0xFFF3F5F9.toInt(),22) }
        prompt=EditText(this).apply { hint="给 ContextAgent 发送消息";textSize=16f;minLines=2;maxLines=5;background=null;setTextColor(ink);setHintTextColor(0xFF9299A5.toInt()) };composer.addView(prompt)
        val row=LinearLayout(this).apply { gravity=android.view.Gravity.CENTER_VERTICAL }
        row.addView(action("＋ 图片") { if(!busy)startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { type="image/*";addCategory(Intent.CATEGORY_OPENABLE) },10) },LinearLayout.LayoutParams(dp(88),dp(42)))
        row.addView(label("本地推理",12f).apply { gravity=android.view.Gravity.CENTER;setTextColor(0xFF86909C.toInt()) },LinearLayout.LayoutParams(0,dp(42),1f))
        sendButton=action("↑",true) { if(busy)requestStop() else if(prompt.text.isNotBlank() || imagePath!=null)launch("vision") }
        sendButton.contentDescription="发送消息或停止生成";row.addView(sendButton,LinearLayout.LayoutParams(dp(48),dp(42)));composer.addView(row);root.addView(composer)
        root.addView(label("内容由本地模型生成，请核对关键信息",11f).apply { gravity=android.view.Gravity.CENTER;setTextColor(0xFF9AA1AC.toInt()) })
        setContentView(root)
        processIntent(intent)
    }
    override fun onNewIntent(value:Intent) { super.onNewIntent(value); setIntent(value); processIntent(value) }
    private fun processIntent(value:Intent) {
        nextNativeDiagnostics=value.getBooleanExtra("native_diagnostics",false)
        value.getStringExtra("model")?.let { models.setSelection(if(it=="qairt")1 else 0) }
        value.getStringExtra("compute")?.let { compute.setSelection(arrayOf("gpu","cpu","npu").indexOf(it).coerceAtLeast(0)) }
        value.getStringExtra("profile")?.let { profiles.setSelection(profileIds.indexOf(it).coerceAtLeast(0)) }
        value.getStringExtra("architecture")?.let { architectures.setSelection(arrayOf("single","split","sft_split").indexOf(it).coerceAtLeast(0)) }
        value.getStringExtra("tool_mode")?.let { toolModes.setSelection(if(it=="sandbox")1 else 0) }
        if(value.hasExtra("task"))personaOverride=value.getStringExtra("persona").orEmpty()
        else value.getStringExtra("persona")?.let { personaOverride=it }
        value.getStringExtra("tool_policy")?.let { toolPolicies.setSelection(arrayOf("adaptive","all","compact").indexOf(it).coerceAtLeast(0)) }
        value.getStringExtra("persona_mode")?.let { personaModes.setSelection(if(it=="wo_p")1 else 0) }
        value.getStringExtra("vision_style")?.let { visionStyles.setSelection(if(it=="paper")1 else 0) }
        value.getStringExtra("visual_policy")?.let {
            visualPolicies.setSelection(if(it=="cached_eager")1 else 0)
            visualPolicyOverride=if(value.hasExtra("task") && it=="tool_first")it else null
        }
        if(value.hasExtra("task") && !value.hasExtra("visual_policy")){visualPolicies.setSelection(0);visualPolicyOverride=null}
        if(value.hasExtra("task") || value.hasExtra("local_visual_only"))localVisualScope.isChecked=value.getBooleanExtra("local_visual_only",false)
        if(value.hasExtra("fewshot"))fewshots.setSelection(arrayOf(0,1,3,10).indexOf(value.getIntExtra("fewshot",0)).coerceAtLeast(0))
        value.getStringExtra("eval_suite")?.let { suiteName=it }
        if(value.hasExtra("threshold"))threshold=value.getIntExtra("threshold",3)
        if(value.hasExtra("task")) {
            imagePath=value.getStringExtra("image");prompt.setText(value.getStringExtra("text").orEmpty())
            if(imagePath==null)preview.setImageDrawable(null)
        } else {
            value.getStringExtra("image")?.let { imagePath=it };value.getStringExtra("text")?.let { prompt.setText(it) }
        }
        value.getStringExtra("task")?.let { launch(it,value.getIntExtra("limit",1),value.getIntExtra("offset",0),incorporateSignals=false) }
    }
    private fun log(s:String) { android.util.Log.i("ContextAgentRunner",s) }
    private fun recordStage(stage:String) {
        // Private operational milestones only: no prompts, credentials or notification content.
        if(stage.length>80 || !stage.matches(Regex("[a-zA-Z0-9_:.-]+")))return
        runCatching { synchronized(progressLock) { progressFile?.appendText(JSONObject().put("at_unix_ms",System.currentTimeMillis()).put("stage",stage).toString()+"\n") } }
            .onFailure {log("阶段记录暂不可写：${it.javaClass.simpleName}")}
    }
    private fun copyAssets(folder:String,target:File) {
        val children=assets.list(folder) ?: emptyArray()
        if(children.isEmpty()) { target.parentFile?.mkdirs(); assets.open(folder).use { input -> target.outputStream().use { input.copyTo(it) } } }
        else { target.mkdirs(); children.forEach { copyAssets("$folder/$it",File(target,it)) } }
    }
    override fun onResume() {
        super.onResume();foreground=true;SignalRuntime.foreground=true
        foregroundHandler.postDelayed(proactiveTick,5_000)
        val component=android.content.ComponentName(this,SelectedNotificationListener::class.java)
        File(filesDir,"contextagent").mkdirs()
        File(filesDir,"contextagent/native-capabilities.json").writeText(JSONObject()
            .put("on_device_speech_available",localSpeech.available())
            .put("offline_speech_engine",localSpeech.engine())
            .put("microphone_granted",checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)==android.content.pm.PackageManager.PERMISSION_GRANTED)
            .put("notification_access_granted",getSystemService(android.app.NotificationManager::class.java).isNotificationListenerAccessGranted(component))
            .put("notification_source_count",SignalRuntime.prefs(this).getStringSet("notification_sources",emptySet()).orEmpty().size).toString(2))
    }
    override fun onPause() {
        foreground=false;SignalRuntime.foreground=false;proactiveSession++;foregroundHandler.removeCallbacks(proactiveTick)
        localSpeech.cancel();voiceDialog?.dismiss();voiceDialog=null
        if(automaticRun)requestStop()
        super.onPause()
    }
    override fun onDestroy() {localSpeech.close();super.onDestroy()}
    private fun clearPerceptionCache() {
        if(Python.isStarted())worker.execute {runCatching {Python.getInstance().getModule("mobile.perception_cache").callAttr("clear")}}
    }
    override fun onStop() {clearPerceptionCache();super.onStop()}
    private fun requestStop() {
        stopRequested=true;recordStage("stop_requested");engine.stop()
        if(busy && !automaticRun)answerView.text="正在停止…"
    }
    private fun checkForegroundContext() {
        if(voiceDialog?.isShowing==true)return
        val scene=getSharedPreferences("assistant",MODE_PRIVATE).getString("scene","").orEmpty().trim()
        val recent=SignalRuntime.records();val context=SignalRuntime.fuse(scene,recent)
        if(context.isBlank() && imagePath==null)return
        val image=imagePath?.let { "$it:${File(it).lastModified()}:${File(it).length()}" }.orEmpty()
        val bytes=java.security.MessageDigest.getInstance("SHA-256").digest((context+"\n"+image).toByteArray())
        val fingerprint=bytes.joinToString("") { "%02x".format(it) }
        if(contextGate.admit(fingerprint,android.os.SystemClock.elapsedRealtime(),foreground,busy,prompt.text.isNotBlank()))
            launch("vision",automatic=true,contextText=context,signalSnapshot=recent)
    }
    private fun launch(task:String,limit:Int=1,offset:Int=0,automatic:Boolean=false,contextText:String?=null,incorporateSignals:Boolean=true,signalSnapshot:org.json.JSONArray?=null) {
        if(busy) { log("正在执行，请等待或停止。"); return }
        localSpeech.cancel();voiceDialog?.dismiss();voiceDialog=null
        busy=true; stopRequested=false;automaticRun=automatic
        if(!automatic) {
            settingsPanel.visibility=android.view.View.GONE;welcomeMark.visibility=android.view.View.GONE;welcomeSubtitle.visibility=android.view.View.GONE
            answerView.text="正在理解上下文…";answerView.textSize=16f;answerView.gravity=android.view.Gravity.START
        }
        sendButton.text="■"
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val choice=models.selectedItemPosition
        val unit=if(choice==1 && profiles.selectedItemPosition!=3) "npu" else compute.selectedItem.toString()
        val recent=signalSnapshot?:if(task=="vision" && incorporateSignals)SignalRuntime.records() else org.json.JSONArray()
        val question=contextText?:if(recent.length()>0)"User message: ${prompt.text}\n"+SignalRuntime.fuse(
            SignalRuntime.prefs(this).getString("scene","").orEmpty(),recent) else prompt.text.toString()
        val selectedImage=imagePath
        val chosenSuite=suiteName;suiteName="mobile_eval.json"
        val profile=if(automatic)"aligned" else profileIds[profiles.selectedItemPosition]
        val persona=personaOverride?:if(task=="vision")getSharedPreferences("assistant",MODE_PRIVATE).getString("persona","").orEmpty() else ""
        personaOverride=null
        val fewshot=arrayOf(0,1,3,10)[fewshots.selectedItemPosition]
        val policy=arrayOf("adaptive","all","compact")[toolPolicies.selectedItemPosition]
        val personaMode=if(personaModes.selectedItemPosition==0)"w_p" else "wo_p"
        val visionStyle=if(visionStyles.selectedItemPosition==0)"compact" else "paper"
        val visualPolicy=ModelRouting.visionPolicy(automatic,visualPolicyOverride?:if(visualPolicies.selectedItemPosition==0)"eager" else "cached_eager")
        visualPolicyOverride=null
        val architecture=if(automatic && architectures.selectedItemPosition==2)"single" else arrayOf("single","split","sft_split")[architectures.selectedItemPosition]
        val toolMode=if(toolModes.selectedItemPosition==0) "live" else "sandbox"
        val nativeDiagnostics=nextNativeDiagnostics;nextNativeDiagnostics=false
        val automaticSession=proactiveSession
        worker.execute {
            var noticed=false
            val runId=System.currentTimeMillis().toString()
            val runDir=File(filesDir,"contextagent/runs/$runId").apply { mkdirs() }
            synchronized(progressLock) {progressFile=File(runDir,"task_progress.jsonl")};recordStage("run_started")
            val taskStart=System.nanoTime();val firstLoadEvent=engine.loadEvents.length()
            val monitor=TelemetryMonitor(deviceTools,File(runDir,"telemetry.jsonl"))
            try {
                if(nativeDiagnostics)NativeDiagnostics.begin(File(runDir,"native_backend.jsonl"))
                require(architecture!="split" || choice==1){"分工实验需要选择7B QAIRT/NPU"}
                ModelRouting.validate(profile,architecture,fewshot)
                engine.choice=if(choice==1)"qairt" else "gguf";engine.compute=unit;engine.architecture=architecture
                engine.performanceMode=task=="performance_test"
                if(engine.performanceMode || task=="cache_study") {
                    require(profile=="sft" && architecture=="sft_split"){"Performance test requires canonical SFT text model"}
                    if(task=="cache_study")require(selectedImage!=null){"Cache study requires an explicitly selected image"}
                    engine.close() // First request measures a fresh wrapper, not a prior UI session.
                }
                val work=File(filesDir,"contextagent")
                copyAssets("repository",work)
                if(!Python.isStarted()) Python.start(AndroidPlatform(this))
                val input=JSONObject().put("task",task).put("limit",limit).put("work_dir",work.absolutePath).put("run_dir",runDir.absolutePath).put("image",selectedImage?:File(work,"data/tools/test_img.png").absolutePath).put("text",question)
                    .put("trigger",if(automatic)"foreground_context" else "manual")
                    .put("context_sources",recent)
                    .put("use_image",selectedImage!=null || task!="vision")
                    .put("persona",persona).put("persona_mode",personaMode).put("fewshot",fewshot)
                    .put("tool_policy",policy).put("vision_style",visionStyle).put("threshold",threshold).put("eval_suite",chosenSuite)
                    .put("visual_policy",visualPolicy)
                    .put("local_visual_only",!automatic && localVisualScope.isChecked && selectedImage!=null && profile=="sft")
                    .put("model",engine.info()).put("profile",profile).put("architecture",architecture).put("tool_mode",toolMode).put("offset",offset)
                File(runDir,"run_config.json").writeText(input.toString(2))
                log("开始 $task · run=$runId")
                val result=when(task) {
                    "asr_test"->JSONObject().put("status","ok").put("asr",localSpeech.decodeFixture()).toString()
                    "signal_probe"->NotificationProbe(this).snapshot().toString()
                    "notification_fixture"->NotificationProbe(this).post().toString()
                    "notification_fixture_delayed"->{Thread.sleep(2_000);NotificationProbe(this).post().toString()}
                    "notification_cleanup"->NotificationProbe(this).clean().toString()
                    "perception_cache_probe"->Python.getInstance().getModule("mobile.perception_cache").callAttr("snapshot_json").toString()
                    "perception_cache_clear"->{val c=Python.getInstance().getModule("mobile.perception_cache");c.callAttr("clear");c.callAttr("snapshot_json").toString()}
                    "perception_cache_fixture"->{
                        check(applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE!=0)
                        Python.getInstance().getModule("mobile.perception_cache").callAttr("put","lifecycle_fixture","synthetic lifecycle fixture","synthetic")
                        Python.getInstance().getModule("mobile.perception_cache").callAttr("snapshot_json").toString()
                    }
                    "cache_study"->Python.getInstance().getModule("mobile.cache_study").callAttr("run",input.toString(),Bridge()).toString()
                    else->Python.getInstance().getModule("mobile.runner").callAttr("run",input.toString(),Bridge()).toString()
                }
                File(runDir,"result.json").writeText(result)
                val sample=JSONObject(result).optJSONArray("samples")?.optJSONObject(0)
                val reply=sample?.optJSONObject("predictions")?.optString("response").orEmpty().trim()
                noticed=automatic && sample?.optString("status")=="ok" && sample.optJSONObject("decision")?.optBoolean("active")==true && reply.isNotBlank() && reply!="None"
                val publish=!automatic || noticed
                runOnUiThread { if(!automatic && stopRequested)answerView.text="已停止本次回复。"
                    else if(publish && (!automatic || foreground && proactiveEnabled && !stopRequested && automaticSession==proactiveSession)) {
                    welcomeMark.visibility=android.view.View.GONE;welcomeSubtitle.visibility=android.view.View.GONE
                    answerView.textSize=16f;answerView.gravity=android.view.Gravity.START;answerView.text=readableResult(result)
                } }
                log("完成 · 记录：${runDir.absolutePath}")
            } catch(t:Throwable) {
                val error=JSONObject().put("status","error").put("error",t.stackTraceToString())
                File(runDir,"error.json").writeText(error.toString(2)); runOnUiThread { if(!automatic)answerView.text=if(stopRequested) "已停止本次回复。" else friendlyFailure(t.toString()) };log(error.toString())
            } finally {
                monitor.close()
                if(stopRequested){engine.close();recordStage("cancelled_model_released")}
                if(task in listOf("performance_test","cache_study")){engine.close();engine.performanceMode=false;recordStage("benchmark_model_released")}
                NativeDiagnostics.end()
                val events=org.json.JSONArray();for(i in firstLoadEvent until engine.loadEvents.length())events.put(engine.loadEvents.getJSONObject(i))
                File(runDir,"model_loads.json").writeText(events.toString(2))
                File(runDir,"task_timing.json").writeText(JSONObject().put("app_task_wall_ms",(System.nanoTime()-taskStart)/1000000).put("model",engine.info()).toString(2))
                recordStage("run_finished");synchronized(progressLock) {progressFile=null}
                busy=false;automaticRun=false
                runOnUiThread { if(automatic)contextGate.complete(android.os.SystemClock.elapsedRealtime(),noticed && foreground && proactiveEnabled && !stopRequested && automaticSession==proactiveSession)
                    sendButton.text="↑";window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
            }
        }
    }
    private fun showSignalSettings() {
        android.app.AlertDialog.Builder(this).setTitle("声音与通知线索")
            .setItems(arrayOf("添加声音线索","选择通知来源","通知访问权限","清空近期线索")) { _,which -> when(which) {
                0->requestSpeech()
                1->chooseNotificationSources()
                2->{
                    val component=android.content.ComponentName(this,SelectedNotificationListener::class.java).flattenToString()
                    try {startActivity(Intent(android.provider.Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
                        .putExtra(android.provider.Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME,component))}
                    catch(_:android.content.ActivityNotFoundException) {
                        try {startActivity(Intent(android.provider.Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))}
                        catch(_:android.content.ActivityNotFoundException){Toast.makeText(this,"请在系统设置中管理通知访问。",Toast.LENGTH_LONG).show()}
                    }
                }
                3->{SignalRuntime.buffer.clear();Toast.makeText(this,"近期线索已清空",Toast.LENGTH_SHORT).show()}
            }}.setNegativeButton("关闭",null).show()
    }
    private fun requestSpeech() {
        if(busy)return
        if(!localSpeech.available()) {
            android.app.AlertDialog.Builder(this).setTitle("离线语音暂不可用")
                .setMessage("这台手机尚未提供可用的离线语音识别。你可以先在当前场景中填写声音线索。")
                .setPositiveButton("知道了",null).show();return
        }
        if(checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)!=android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(android.Manifest.permission.RECORD_AUDIO),21);return
        }
        val dialog=android.app.AlertDialog.Builder(this).setTitle("添加声音线索").setMessage("正在本机识别，请说话…")
            .setNegativeButton("取消") { _,_->localSpeech.cancel() }.create()
        dialog.setOnCancelListener { localSpeech.cancel() };voiceDialog=dialog;dialog.show()
        localSpeech.start({text ->
            voiceDialog?.dismiss();voiceDialog=null
            if(foreground) {
                val editor=EditText(this).apply { setText(text);minLines=3;maxLines=6;filters=arrayOf(android.text.InputFilter.LengthFilter(2000)) }
                android.app.AlertDialog.Builder(this).setTitle("确认声音线索").setMessage("确认后用于最近10分钟的场景判断。")
                    .setView(editor).setPositiveButton("加入场景") { _,_->
                        SignalRuntime.buffer.offer("speech","audio","user-confirmed speech",editor.text.toString(),System.currentTimeMillis(),android.os.SystemClock.elapsedRealtime())
                        Toast.makeText(this,"声音线索已加入",Toast.LENGTH_SHORT).show()
                    }.setNegativeButton("取消",null).show()
            }
        },{message -> voiceDialog?.dismiss();voiceDialog=null;if(foreground)Toast.makeText(this,message,Toast.LENGTH_LONG).show()})
    }
    override fun onRequestPermissionsResult(requestCode:Int,permissions:Array<out String>,grantResults:IntArray) {
        super.onRequestPermissionsResult(requestCode,permissions,grantResults)
        if(requestCode==21 && grantResults.firstOrNull()==android.content.pm.PackageManager.PERMISSION_GRANTED)
            foregroundHandler.post { if(foreground)requestSpeech() }
    }
    private fun chooseNotificationSources() {
        val apps=packageManager.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER),0)
            .map { it.activityInfo.applicationInfo }.distinctBy { it.packageName }.sortedBy { packageManager.getApplicationLabel(it).toString() }
        val prefs=SignalRuntime.prefs(this);val selected=prefs.getStringSet("notification_sources",emptySet()).orEmpty().toMutableSet()
        val labels=apps.map { packageManager.getApplicationLabel(it).toString() }.toTypedArray()
        android.app.AlertDialog.Builder(this).setTitle("仅在前台处理所选应用的新消息")
            .setMultiChoiceItems(labels,apps.map { it.packageName in selected }.toBooleanArray()) { _,which,checked ->
                if(checked)selected.add(apps[which].packageName) else selected.remove(apps[which].packageName)
            }.setPositiveButton("使用所选来源") { _,_->
                prefs.edit().putStringSet("notification_sources",selected).putBoolean("notification_context_enabled",selected.isNotEmpty()).apply()
                SignalRuntime.buffer.clear("notification")
                Toast.makeText(this,if(selected.isEmpty())"通知线索已关闭" else "已选择来源；请在通知访问权限中允许。",Toast.LENGTH_LONG).show()
            }.setNeutralButton("全部关闭") { _,_->
                prefs.edit().remove("notification_sources").putBoolean("notification_context_enabled",false).apply();SignalRuntime.buffer.clear("notification")
            }.setNegativeButton("取消",null).show()
    }
    private fun friendlyFailure(detail:String):String {
        val text=detail.lowercase()
        return when {
            "cancel" in text || "用户停止" in text -> "已停止本次回复。"
            "context_budget" in text -> "这条消息有些长，请精简内容后重试。"
            "permission" in text || "权限" in text -> "需要相关访问权限，请在设置中允许后再试。"
            "ssl" in text || "tls" in text || "timeout" in text || "connection" in text -> "网络连接暂时不可用，请稍后再试。"
            "missing model" in text || "no such file" in text -> "模型尚未准备好，请检查模型设置。"
            else -> "这次没能整理出可靠的结果，请换个说法再试。"
        }
    }
    private fun readableResult(raw:String):String {
        val value=JSONObject(raw)
        if(value.optString("status")=="cancelled")return "已停止本次回复。"
        val samples=value.optJSONArray("samples")
        if(samples!=null && samples.length()>1) {
            val ok=(0 until samples.length()).count { samples.getJSONObject(it).optString("status")=="ok" }
            return "已完成 ${samples.length()} 项检查，其中 $ok 项正常返回。完整记录可从实验室导出。"
        }
        if(samples!=null && samples.length()==1) {
            val sample=samples.getJSONObject(0)
            val prediction=sample.optJSONObject("predictions")
            if(sample.optString("status")!="ok")return friendlyFailure(sample.toString())
            val reply=prediction?.optString("response")?.trim().orEmpty()
            return if(reply.isNotEmpty() && reply!="None")reply else "暂时没有补充建议。你可以换个问题，或添加一张图片。"
        }
        val tools=value.optJSONArray("tools")
        if(tools!=null) {
            val failed=(0 until tools.length()).map { tools.getJSONObject(it) }.firstOrNull { it.optJSONObject("results")?.optString("status")=="error" }
            return if(failed==null) "只读工具检查完成。" else friendlyFailure(failed.toString())
        }
        return if(value.optString("status") in listOf("ok","completed")) "检查已完成，可继续发送消息。" else friendlyFailure(raw)
    }
    inner class Bridge {
        fun modelInfo():String=engine.info().toString()
        fun logLine(text:String) { log(text) }
        fun cancelled():Boolean = stopRequested
        fun complete(payload:String):String { check(!stopRequested){"用户停止"};return engine.complete(payload) }
        fun readOnlyTool(payload:String):String { check(!stopRequested){"用户停止"};val result=deviceTools.readOnlyTool(payload);check(!stopRequested){"用户停止"};return result }
        fun deviceSnapshot():String = deviceTools.snapshot()
    }
    override fun onActivityResult(requestCode:Int,resultCode:Int,data:Intent?) {
        super.onActivityResult(requestCode,resultCode,data)
        if(requestCode==11 && resultCode==RESULT_OK) data?.data?.let { uri ->
            worker.execute {
                try {
                    val root=File(filesDir,"contextagent/runs")
                    contentResolver.openOutputStream(uri)?.use { output ->
                        java.util.zip.ZipOutputStream(output).use { zip ->
                            root.walkTopDown().filter { it.isFile }.forEach { f ->
                                zip.putNextEntry(java.util.zip.ZipEntry(f.relativeTo(root).path))
                                f.inputStream().use { it.copyTo(zip) }; zip.closeEntry()
                            }
                        }
                    }
                    log("运行记录已导出")
                } catch(t:Throwable) { log("导出失败：${t.message}") }
            }
        }
        if(requestCode==10 && resultCode==RESULT_OK) data?.data?.let { uri ->
            val dest=File(filesDir,"selected-image.jpg")
            val bitmap=android.graphics.ImageDecoder.decodeBitmap(android.graphics.ImageDecoder.createSource(contentResolver,uri)) { decoder,info,_ ->
                decoder.allocator=android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE
                val scale=768.0f/maxOf(info.size.width,info.size.height).coerceAtLeast(768)
                decoder.setTargetSize((info.size.width*scale).toInt().coerceAtLeast(1),(info.size.height*scale).toInt().coerceAtLeast(1))
            }
            dest.outputStream().use { bitmap.compress(android.graphics.Bitmap.CompressFormat.JPEG,90,it) }; bitmap.recycle()
            imagePath=dest.absolutePath; preview.setImageURI(android.net.Uri.fromFile(dest)); log("图片已选择：$imagePath")
        }
    }
}
