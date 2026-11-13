package org.suraksha.wear.ui

/**
 * Suraksha's sentence, broken into the pieces she says one at a time.
 *
 * A whole reply set as a block of small type is unreadable on a wrist and nobody reads it anyway
 * while a voice is talking over it. So the words arrive the way a song's words do: one short line,
 * held while it is being spoken, then gone. The full text is kept for afterwards.
 *
 * Splitting happens at the places a speaker pauses — the danda, a question mark, a comma — and only
 * then, if a piece is still too wide for the screen, at a space.
 */
object SpokenLines {
    /** About as much Devanagari as fits on two lines of a 396px face at reading size. */
    private const val MAX_CHARS = 34

    /** Where a speaker pauses: Devanagari danda, and the usual Latin enders. */
    private val SENTENCE = Regex("(?<=[।?!…])\\s*")
    private val CLAUSE = Regex("(?<=[,;:—-])\\s*")

    fun split(say: String): List<String> {
        val whole = say.trim()
        if (whole.isEmpty()) return emptyList()
        val lines = SENTENCE.split(whole)
            .flatMap { if (it.length <= MAX_CHARS) listOf(it) else CLAUSE.split(it) }
            .flatMap { if (it.length <= MAX_CHARS) listOf(it) else wrap(it) }
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        return lines.ifEmpty { listOf(whole) }
    }

    /** A clause with no punctuation left to break on: split on spaces, as evenly as it allows. */
    private fun wrap(clause: String): List<String> {
        val out = mutableListOf<String>()
        val line = StringBuilder()
        for (word in clause.split(" ")) {
            if (line.isNotEmpty() && line.length + 1 + word.length > MAX_CHARS) {
                out.add(line.toString())
                line.clear()
            }
            if (line.isNotEmpty()) line.append(' ')
            line.append(word)
        }
        if (line.isNotEmpty()) out.add(line.toString())
        return out
    }

    /**
     * How long each line stays up, sharing the clip between them by length.
     *
     * [clipMs] of 0 means the clip never played or its length is unknown, in which case the lines
     * are paced at a speaking rate instead, so the words still read at the speed of a voice.
     */
    fun timings(lines: List<String>, clipMs: Int): List<Long> {
        if (lines.isEmpty()) return emptyList()
        val chars = lines.sumOf { it.length }.coerceAtLeast(1)
        if (clipMs <= 0) {
            return lines.map { (it.length * 78L).coerceIn(1_100L, 4_500L) }
        }
        return lines.map { (clipMs.toLong() * it.length / chars).coerceAtLeast(600L) }
    }
}
