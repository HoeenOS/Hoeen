Camera Hoeen
============

Photos and videos with your camera like macOS's Photo Booth, in the MacTahoe look (GTK 4 / libadwaita). It replaces
Camera (Snapshot).

- The camera's picture, mirrored like a mirror (the menu switches that off); Photo or Video, the shutter (white for
  photos, red for videos, a square while recording with the time running), Effects: Mono, Sepia, Vivid, Thermal,
  X-Ray, Cross Process.
- A timer of 3 or 10 seconds counts down in big numbers before a photo; a white flash when it is taken.
- Photos go to `~/Pictures/Camera` (JPEG), videos to `~/Videos/Camera` (WebM: VP8 and Opus, with the default
  microphone); what is saved looks like the picture shown. The strip at the bottom shows the newest ones; a click
  opens them, a right click shows them in Files or moves them to the trash.
- Several cameras: a list in the header; cameras plugged in later appear on their own. Space or Enter takes the photo
  or starts and stops the video.

The camera comes from GStreamer's device monitor (PipeWire, else V4L2); cameras that send MJPEG are decoded with
jpegdec, so 1080p runs at full speed. `HOEEN_CAMERA_TEST=1` shows a test picture and records silence (for testing
without opening the real camera and microphone).

Install (the package `hoeen-camera`; `hoeen-desktop` brings it on new systems):

    ./install.sh
