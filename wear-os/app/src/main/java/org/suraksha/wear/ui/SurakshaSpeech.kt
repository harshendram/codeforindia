package org.suraksha.wear.ui

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.Text

/**
 * One line of Suraksha's, held while she says it, then gone.
 *
 * Her whole reply set in small type was unreadable at a glance and nobody reads a block of text
 * while a voice is talking over it. A single line at reading size, fading up as the next one takes
 * over, is how words are shown over music, and it works for the same reason: it asks for a glance,
 * not a read.
 */
@Composable
fun SpokenLine(line: String, index: Int, alarm: Boolean) {
    AnimatedContent(
        targetState = line to index,
        transitionSpec = {
            (fadeIn(tween(420)) + slideInVertically(tween(420)) { it / 3 })
                .togetherWith(fadeOut(tween(260)) + slideOutVertically(tween(260)) { -it / 3 })
        },
        label = "spoken-line",
    ) { (text, _) ->
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 58.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = text,
                fontSize = 17.sp,
                fontWeight = FontWeight.Medium,
                lineHeight = 23.sp,
                color = if (alarm) Color(0xFFFEE2E2) else SurakshaColors.Ink,
                textAlign = TextAlign.Center,
                maxLines = 3,
            )
        }
    }
}

/**
 * What Suraksha said, afterwards.
 *
 * She may not have caught it the first time — a watch speaker, a noisy room, a voice that is not
 * her daughter's. Only Suraksha's side is kept: her own words read back to her are no use, and the
 * point of this screen is to answer "what did it say?".
 */
@Composable
fun TranscriptScreen(lines: List<String>, alarm: Boolean, onClose: () -> Unit) {
    val listState = rememberScalingLazyListState()
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(if (alarm) Color(0xFF160709) else Color(0xFF080F17))
    ) {
        ScalingLazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            item {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        text = "SURAKSHA ने कहा",
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        letterSpacing = 2.sp,
                        color = if (alarm) SurakshaColors.Red else SurakshaColors.Teal,
                    )
                    Spacer(modifier = Modifier.height(2.dp))
                }
            }
            if (lines.isEmpty()) {
                item {
                    Text(
                        text = "अभी कुछ नहीं कहा।",
                        fontSize = 14.sp,
                        color = SurakshaColors.InkFaint,
                        textAlign = TextAlign.Center,
                    )
                }
            }
            items(lines) { said ->
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(16.dp))
                        .background(if (alarm) SurakshaColors.SurfaceAlarm else SurakshaColors.Surface)
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                ) {
                    Text(
                        text = said,
                        fontSize = 15.sp,
                        lineHeight = 21.sp,
                        color = SurakshaColors.Ink,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }
            item {
                Button(
                    onClick = onClose,
                    colors = ButtonDefaults.buttonColors(
                        backgroundColor = Color(0xFF1F2D3F),
                        contentColor = SurakshaColors.InkSoft,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("वापस", fontSize = 14.sp)
                }
            }
        }
    }
}
