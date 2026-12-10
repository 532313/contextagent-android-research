package dev.contextagent.runner

data class ContextSignal(val id:String,val source:String,val origin:String,val text:String,
    val wallMs:Long,val elapsedMs:Long,val truncated:Boolean)

/** In-memory observations only. Expiry uses monotonic time; snapshots never extend it. */
class ContextSignalBuffer(private val ttlMs:Long=600_000,private val maxEntries:Int=4) {
    private val entries=linkedMapOf<String,ContextSignal>()
    @Synchronized fun snapshot(now:Long):List<ContextSignal> {
        entries.entries.removeAll { now-it.value.elapsedMs>=ttlMs || now<it.value.elapsedMs }
        return entries.values.sortedBy { it.elapsedMs }
    }
    @Synchronized fun offer(id:String,source:String,origin:String,text:String,wallMs:Long,elapsedMs:Long):Boolean {
        snapshot(elapsedMs)
        val clean=text.map { if(it.isISOControl())' ' else it }.joinToString("").replace(Regex("\\s+")," ").trim()
        if(clean.isEmpty())return false
        val value=clean.take(240)
        if(entries[id]?.let { it.source==source && it.origin==origin && it.text==value }==true)return false
        entries.remove(id)
        entries[id]=ContextSignal(id,source,origin.take(80),value,wallMs,elapsedMs,clean.length>value.length)
        while(entries.size>maxEntries)entries.remove(entries.keys.first())
        return true
    }
    fun offerNotification(packageName:String,id:String,enabled:Boolean,foreground:Boolean,allowed:Set<String>,
        wallMs:Long,elapsedMs:Long,readText:()->String):Boolean {
        // Deliberately defer inspecting extras until every user selection gate passes.
        if(!enabled || !foreground || packageName !in allowed)return false
        val text=readText()
        if(Regex("(?i)\\b(otp|verification|authentication|password|passcode)\\b|one[- ]time|验证码|驗證碼|密码|密碼").containsMatchIn(text))return false
        return offer("notification:$id","notification",packageName,text,wallMs,elapsedMs)
    }
    @Synchronized fun clear(source:String?=null,origin:String?=null) {
        if(source==null && origin==null)entries.clear()
        else entries.entries.removeAll { (source==null || it.value.source==source) && (origin==null || it.value.origin==origin) }
    }
}
