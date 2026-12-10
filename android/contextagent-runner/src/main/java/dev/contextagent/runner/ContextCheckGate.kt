package dev.contextagent.runner

/** Session-scoped event deduplication and notification cooldown, using monotonic time. */
class ContextCheckGate(private val cooldownMs:Long=300_000) {
    private val seen=linkedSetOf<String>()
    private var pending=false
    private var lastNotice:Long?=null
    fun admit(fingerprint:String?,now:Long,foreground:Boolean,busy:Boolean,composing:Boolean):Boolean {
        if(!foreground || busy || composing || pending || fingerprint.isNullOrBlank())return false
        if(fingerprint in seen || lastNotice?.let { now-it<cooldownMs }==true)return false
        seen.add(fingerprint);if(seen.size>64)seen.remove(seen.first())
        pending=true;return true
    }
    fun complete(now:Long,noticed:Boolean) { if(pending && noticed)lastNotice=now;pending=false }
    fun reset() { seen.clear();pending=false;lastNotice=null }
}
