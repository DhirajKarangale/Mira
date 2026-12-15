/**
 * Optional playback coordination port for Speech-to-Text (modules/mic).
 *
 * Allows an external TTS/playback system to be wired in at app startup for
 * echo suppression, volume ducking, and voice stop commands without importing
 * any TTS module inside modules/mic.
 */

export interface PlaybackCoordinator {
  isPlaying(): boolean;
  isDucked(): boolean;
  getLastPlaybackEnd(): number;
  duckVolume(ratio?: number): void;
  restoreVolume(): void;
  stopAll(): void;
  isEcho(text: string): boolean;
}

export const NOOP_PLAYBACK_COORDINATOR: PlaybackCoordinator = {
  isPlaying: () => false,
  isDucked: () => false,
  getLastPlaybackEnd: () => 0,
  duckVolume: () => {},
  restoreVolume: () => {},
  stopAll: () => {},
  isEcho: () => false,
};
