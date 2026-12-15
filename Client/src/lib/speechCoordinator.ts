/**
 * App-level Speech Coordinator
 *
 * Bridges the independent Speech-to-Text module (modules/mic) and
 * Text-to-Speech module (modules/voice) at the application boundary so
 * neither module imports from the other.
 */

import {
  micManager,
  NOOP_PLAYBACK_COORDINATOR,
  type PlaybackCoordinator,
} from "@/modules/mic";
import { audioPlayer, voiceQueueManager } from "@/modules/voice";

export const ttsPlaybackCoordinator: PlaybackCoordinator = {
  isPlaying: () =>
    audioPlayer.isPlaying ||
    voiceQueueManager.getCurrentPlaying() !== null ||
    voiceQueueManager.getSnapshot().totalInQueue > 0,
  isDucked: () => audioPlayer.isDucked,
  getLastPlaybackEnd: () => audioPlayer.lastPlaybackEnd,
  duckVolume: (ratio = 0.15) => audioPlayer.duckVolume(ratio),
  restoreVolume: () => audioPlayer.restoreVolume(),
  stopAll: () => {
    voiceQueueManager.stopAll();
    audioPlayer.stop();
  },
  isEcho: (text: string) => voiceQueueManager.isSelfEcho(text),
};

/**
 * Attaches the TTS playback coordinator to the STT manager.
 * Returns a cleanup function that detaches it back to a no-op adapter.
 */
export function attachSpeechCoordinator(): () => void {
  micManager.setPlaybackCoordinator(ttsPlaybackCoordinator);
  return () => {
    micManager.setPlaybackCoordinator(NOOP_PLAYBACK_COORDINATOR);
  };
}
