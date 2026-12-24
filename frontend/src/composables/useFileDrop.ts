import { ref, type Ref } from "vue";

import { transferFiles } from "@/composables/useFileAttachment";

export interface FileDrop {
  /** True while files are dragged over the drop target. */
  draggingFiles: Ref<boolean>;
  onDragOver: (event: DragEvent) => void;
  onDragLeave: (event: DragEvent) => void;
  onDrop: (event: DragEvent) => void;
}

/**
 * Dropping files on an element. Only files count: dragged text and canvas nodes go on as before.
 * A drop stops here, so nothing behind the element takes the same files.
 */
export function useFileDrop(onFiles: (files: File[]) => void, enabled: () => boolean): FileDrop {
  const draggingFiles = ref(false);

  function accepts(event: DragEvent): boolean {
    return enabled() && Boolean(event.dataTransfer?.types.includes("Files"));
  }

  function onDragOver(event: DragEvent): void {
    if (!accepts(event)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    draggingFiles.value = true;
  }

  /** Moving onto a child also leaves the element, so only a real exit ends the drag. */
  function onDragLeave(event: DragEvent): void {
    const target = event.currentTarget as Node | null;
    if (target?.contains(event.relatedTarget as Node | null)) return;
    draggingFiles.value = false;
  }

  function onDrop(event: DragEvent): void {
    draggingFiles.value = false;
    if (!accepts(event)) return;
    event.preventDefault();
    event.stopPropagation();
    onFiles(transferFiles(event.dataTransfer));
  }

  return { draggingFiles, onDragOver, onDragLeave, onDrop };
}
