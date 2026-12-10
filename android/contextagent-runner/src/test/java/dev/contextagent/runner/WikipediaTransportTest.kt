package dev.contextagent.runner

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The encyclopedia tool moved to the api.wikimedia.org REST host because the
 * en.wikipedia.org host resolves to a hijacked address on some networks.
 * These tests pin the response parsing and the source attribution; they do
 * not touch the network.
 */
class WikipediaTransportTest {
    private val sample="""{"pages":[{"id":57079,"key":"Lettuce","title":"Lettuce","excerpt":"<span class=\"searchmatch\">Lettuce</span> (Lactuca sativa) is an annual plant of the family Asteraceae mostly grown as a leaf vegetable.","description":"Leaf vegetable"}]}"""

    @Test fun extractsTitleAndStripsHighlightMarkup(){
        val page=DeviceTools.parseWikipediaPayload(sample)
        val text=page.getString("text")
        assertTrue(text.contains("Leaf vegetable."))
        assertTrue(text.contains("Lettuce (Lactuca sativa) is an annual plant"))
        assertTrue(!text.contains("searchmatch"))
        assertTrue(!text.contains("<"))
        assertEquals("Lettuce",page.getString("title"))
        assertEquals(57079L,page.getLong("id"))
        assertEquals(false,page.getBoolean("truncated"))
    }

    @Test fun usesTheWikimediaApiHost(){
        val uri=java.net.URI.create(DeviceTools.wikipediaSearchUrl("lettuce"))
        assertEquals("api.wikimedia.org",uri.host)
        assertEquals("https",uri.scheme)
        assertEquals("/core/v1/wikipedia/en/search/page",uri.path)
        assertEquals("q=lettuce&limit=1",uri.rawQuery)
    }

    @Test fun rejectsEmptyAndOversizedQueries(){
        for (bad in listOf("","   ","x".repeat(301)))
            try { DeviceTools.wikipediaSearchUrl(bad); throw AssertionError("expected rejection for $bad") }
            catch (e:IllegalArgumentException) { assertEquals("Invalid encyclopedia query",e.message) }
    }

    @Test fun encodesQueryParametersAndTruncatesLongExtracts(){
        assertEquals("q=leafy+green&limit=1",java.net.URI.create(DeviceTools.wikipediaSearchUrl("leafy green")).rawQuery)
        val long=sample.replace("mostly grown as a leaf vegetable.","word ".repeat(400))
        val page=DeviceTools.parseWikipediaPayload(long)
        assertEquals(true,page.getBoolean("truncated"))
        assertEquals(600,page.getString("text").length)
    }

    @Test fun rejectsEmptySearchResults(){
        try { DeviceTools.parseWikipediaPayload("{\"pages\":[]}"); throw AssertionError("expected no result") }
        catch(e:IllegalStateException){ assertEquals("No encyclopedia result",e.message) }
    }

    @Test fun rejectsEmptyContentRatherThanReturningPunctuation(){
        try { DeviceTools.parseWikipediaPayload("{\"pages\":[{\"id\":1,\"title\":\"Empty\"}]}"); throw AssertionError("expected no content") }
        catch(e:IllegalStateException){ assertEquals("No encyclopedia extract",e.message) }
    }
}
