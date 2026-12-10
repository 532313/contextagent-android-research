package dev.contextagent.runner

import org.json.JSONObject
import java.io.File
import java.text.Normalizer
import java.util.regex.Pattern

/** Byte-level BPE from the bundle's own tokenizer.json, used only for admission budgets. */
class QwenTokenizer(file: File) {
    private val ranks=HashMap<String,Int>()
    private val bytes=Array(256){""}
    private val split:Pattern
    private val special:Pattern
    private val nfc:Boolean
    private val cache=object:LinkedHashMap<String,Int>(512,.75f,true) {
        override fun removeEldestEntry(eldest:MutableMap.MutableEntry<String,Int>?)=size>2048
    }
    init {
        val value=JSONObject(file.readText())
        require(value.getJSONObject("model").getString("type")=="BPE")
        nfc=value.optJSONObject("normalizer")?.optString("type")=="NFC"
        val pre=value.getJSONObject("pre_tokenizer")
        val parts=pre.getJSONArray("pretokenizers")
        require(parts.getJSONObject(0).getString("type")=="Split")
        require(parts.getJSONObject(1).getString("type")=="ByteLevel")
        require(!parts.getJSONObject(1).getBoolean("add_prefix_space"))
        // Android's ICU regex is Unicode-aware and rejects the JVM-only UCC flag.
        split=Pattern.compile(parts.getJSONObject(0).getJSONObject("pattern").getString("Regex"))
        val added=value.getJSONArray("added_tokens")
        val literals=(0 until added.length()).map{added.getJSONObject(it).getString("content")}.sortedByDescending{it.length}
        special=Pattern.compile(literals.joinToString("|"){Pattern.quote(it)})
        val visible=(33..126).toList()+(161..172).toList()+(174..255).toList()
        visible.forEach{bytes[it]=it.toChar().toString()}
        var extra=256
        for(i in 0..255) if(bytes[i].isEmpty()) bytes[i]=(extra++).toChar().toString()
        val merges=value.getJSONObject("model").getJSONArray("merges")
        for(i in 0 until merges.length()) {
            val pair=merges.optJSONArray(i)
            val entries=if(pair!=null) listOf(pair.getString(0),pair.getString(1)) else merges.getString(i).split(' ',limit=2)
            require(entries.size==2)
            ranks[entries[0]+"\u0000"+entries[1]]=i
        }
    }
    private fun bpe(piece:String):Int {
        cache[piece]?.let{return it}
        var tokens=piece.toByteArray(Charsets.UTF_8).map{bytes[it.toInt() and 255]}
        while(tokens.size>1) {
            var best=Int.MAX_VALUE;var left="";var right=""
            for(i in 0 until tokens.lastIndex) {
                val rank=ranks[tokens[i]+"\u0000"+tokens[i+1]] ?: continue
                if(rank<best) {best=rank;left=tokens[i];right=tokens[i+1]}
            }
            if(best==Int.MAX_VALUE) break
            val next=ArrayList<String>();var i=0
            while(i<tokens.size) {
                if(i<tokens.lastIndex && tokens[i]==left && tokens[i+1]==right) {next.add(left+right);i+=2}
                else {next.add(tokens[i]);i++}
            }
            tokens=next
        }
        cache[piece]=tokens.size
        return tokens.size
    }
    private fun ordinary(raw:String):Int {
        val text=if(nfc) Normalizer.normalize(raw,Normalizer.Form.NFC) else raw
        val matcher=split.matcher(text);var end=0;var count=0
        while(matcher.find()) {
            if(matcher.start()>end) count+=bpe(text.substring(end,matcher.start()))
            count+=bpe(matcher.group());end=matcher.end()
        }
        if(end<text.length) count+=bpe(text.substring(end))
        return count
    }
    fun count(text:String):Int {
        val matcher=special.matcher(text);var end=0;var count=0
        while(matcher.find()) {count+=ordinary(text.substring(end,matcher.start()))+1;end=matcher.end()}
        return count+ordinary(text.substring(end))
    }
}
