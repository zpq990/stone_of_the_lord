import { describe, expect, it } from "vitest";

import { validateVideoFiles, videoFormSchema } from "@/lib/validators";

function makeFile(name: string, type: string, size = 10): File {
  return new File([new Uint8Array(size)], name, { type });
}

describe("videoFormSchema", () => {
  it("defaults subtitles, tts and storyboard to false and accepts true toggles", () => {
    const parsed = videoFormSchema.parse({ brief: "做一段口播" });
    expect(parsed.subtitles).toBe(false);
    expect(parsed.tts).toBe(false);
    expect(parsed.storyboard).toBe(false);
    expect(
      videoFormSchema.parse({
        brief: "做一段口播",
        subtitles: true,
        tts: true,
        storyboard: true,
      }).storyboard,
    ).toBe(true);
  });
});

describe("validateVideoFiles", () => {
  it("accepts a valid image and optional audio", () => {
    const images = [makeFile("a.png", "image/png")];
    const audio = makeFile("voice.mp3", "audio/mpeg");
    expect(validateVideoFiles(images, audio)).toBeNull();
    expect(validateVideoFiles(images, null)).toBeNull();
  });

  it("requires at least one image", () => {
    expect(validateVideoFiles([], null)).toBe("请至少选择 1 张图片");
  });

  it("enforces the image count limit", () => {
    const images = Array.from({ length: 3 }, (_, index) =>
      makeFile(`${index}.png`, "image/png"),
    );
    expect(validateVideoFiles(images, null, { maxImages: 2 })).toBe(
      "最多选择 2 张图片",
    );
  });

  it("rejects unsupported image and audio types", () => {
    expect(
      validateVideoFiles([makeFile("a.gif", "image/gif")], null),
    ).toBe("图片仅支持 PNG / JPEG / WebP");
    expect(
      validateVideoFiles(
        [makeFile("a.png", "image/png")],
        makeFile("voice.txt", "text/plain"),
      ),
    ).toBe("音频仅支持 MP3 / WAV / M4A / OGG / FLAC / AAC");
  });

  it("enforces per-file size limits", () => {
    expect(
      validateVideoFiles([makeFile("a.png", "image/png", 10)], null, {
        maxImageBytes: 5,
      }),
    ).toBe("单张图片不能超过 0MB");
    expect(
      validateVideoFiles(
        [makeFile("a.png", "image/png")],
        makeFile("voice.mp3", "audio/mpeg", 10),
        { maxAudioBytes: 5 },
      ),
    ).toBe("音频不能超过 0MB");
  });
});
