# Narration clips

The film speaks each line in `narration.json` at its stop and waits for the voice to finish.

Until recorded clips exist, it uses the device's own voice for the chosen language (Spanish, English, German or French).

To use recorded clips, add one MP3 per line and per language:

```
audio/es/<id>.mp3
audio/en/<id>.mp3
audio/de/<id>.mp3
audio/fr/<id>.mp3
```

`<id>` is the `id` field in `narration.json`, for example `audio/es/04-bomba-hoy.mp3`.

There are 29 lines, so 29 files per language and 116 in all. The film times itself to the length of each clip, so no other change is needed. If the first clip is missing, the film falls back to the device voice for the rest of the visit.
