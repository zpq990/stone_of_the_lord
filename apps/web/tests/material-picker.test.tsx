import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MaterialPicker } from "@/components/video/material-picker";
import type { FileMeta } from "@/lib/api/aliases";

vi.mock("@/components/video/authenticated-media", () => ({
  AuthenticatedImage: ({ alt }: { alt: string }) => (
    <div data-testid="thumbnail" aria-label={alt} />
  ),
}));

vi.mock("@/lib/api/queries", () => ({
  useMaterialsInfinite: () => ({
    data: {
      pages: [
        {
          items: [
            {
              id: "image-1",
              type: "image",
              filename: "first.png",
              mimeType: "image/png",
              sizeBytes: 100,
              checksum: "a",
              source: "user_upload",
              downloadUrl: "/api/v1/files/image-1",
              createdAt: "2026-12-03T08:00:00Z",
            },
            {
              id: "image-2",
              type: "image",
              filename: "second.png",
              mimeType: "image/png",
              sizeBytes: 100,
              checksum: "b",
              source: "user_upload",
              downloadUrl: "/api/v1/files/image-2",
              createdAt: "2026-12-03T08:01:00Z",
            },
            {
              id: "image-3",
              type: "image",
              filename: "third.png",
              mimeType: "image/png",
              sizeBytes: 100,
              checksum: "c",
              source: "user_upload",
              downloadUrl: "/api/v1/files/image-3",
              createdAt: "2026-12-03T08:02:00Z",
            },
          ],
        },
      ],
    },
    isPending: false,
    isError: false,
    hasNextPage: false,
    isFetchingNextPage: false,
    fetchNextPage: vi.fn(),
  }),
}));

function imageButton(filename: string): HTMLButtonElement {
  const button = screen.getByText(filename).closest("button");
  if (!button) throw new Error(`missing button for ${filename}`);
  return button;
}

describe("MaterialPicker", () => {
  it("confirms selected library images in order", async () => {
    const onConfirm = vi.fn();
    render(
      <MaterialPicker
        kind="image"
        open
        onOpenChange={vi.fn()}
        selected={[]}
        maxSelectable={2}
        onConfirm={onConfirm}
      />,
    );

    const user = userEvent.setup();
    await user.click(imageButton("first.png"));
    await user.click(imageButton("second.png"));
    await user.click(screen.getByRole("button", { name: "确认选择" }));

    const items = onConfirm.mock.calls[0][0] as FileMeta[];
    expect(items.map((item) => item.id)).toEqual(["image-1", "image-2"]);
  });

  it("stops adding images once the limit is reached", async () => {
    const onConfirm = vi.fn();
    render(
      <MaterialPicker
        kind="image"
        open
        onOpenChange={vi.fn()}
        selected={[]}
        maxSelectable={1}
        onConfirm={onConfirm}
      />,
    );

    const user = userEvent.setup();
    await user.click(imageButton("first.png"));
    expect(imageButton("third.png")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "确认选择" }));

    const items = onConfirm.mock.calls[0][0] as FileMeta[];
    expect(items.map((item) => item.id)).toEqual(["image-1"]);
  });
});
