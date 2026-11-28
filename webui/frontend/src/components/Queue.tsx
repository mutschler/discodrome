import { useMemo } from "react";
import {
  closestCenter,
  DndContext,
  DragEndEvent,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { formatDuration } from "../api";
import type { Song } from "../types";
import { Cover } from "./Cover";

interface Props {
  queue: Song[];
  onMove: (fromIndex: number, toIndex: number) => void;
  onRemove: (index: number) => void;
  onClear: () => void;
  onShuffle: () => void;
}

interface Entry {
  key: string; // unique even if the same song is queued twice
  song: Song;
}

function SortableRow({ entry, onRemove }: { entry: Entry; onRemove: () => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: entry.key,
  });
  const style = { transform: CSS.Transform.toString(transform), transition };

  return (
    <li ref={setNodeRef} style={style} className={`track${isDragging ? " dragging" : ""}`}>
      <button className="handle" aria-label="Drag to reorder" {...attributes} {...listeners}>
        ⋮⋮
      </button>
      <Cover coverId={entry.song.cover_id} size={40} />
      <div className="track-text">
        <span className="track-title">{entry.song.title}</span>
        <span className="track-meta">
          {entry.song.artist} · {entry.song.album}
        </span>
      </div>
      <span className="duration">{formatDuration(entry.song.duration)}</span>
      <button className="icon" aria-label={`Remove ${entry.song.title}`} onClick={onRemove}>
        ✕
      </button>
    </li>
  );
}

export function Queue({ queue, onMove, onRemove, onClear, onShuffle }: Props) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const entries: Entry[] = useMemo(() => {
    const seen = new Map<string, number>();
    return queue.map((song) => {
      const n = seen.get(song.id) ?? 0;
      seen.set(song.id, n + 1);
      return { key: `${song.id}#${n}`, song };
    });
  }, [queue]);

  function handleDragEnd({ active, over }: DragEndEvent) {
    if (!over || active.id === over.id) return;
    const from = entries.findIndex((entry) => entry.key === active.id);
    const to = entries.findIndex((entry) => entry.key === over.id);
    if (from !== -1 && to !== -1) onMove(from, to);
  }

  return (
    <section className="panel queue">
      <header className="panel-header">
        <h2>Queue {queue.length > 0 && <span className="muted">({queue.length})</span>}</h2>
        <div className="row">
          <button disabled={queue.length < 2} onClick={onShuffle}>
            Shuffle
          </button>
          <button className="danger" disabled={queue.length === 0} onClick={onClear}>
            Clear
          </button>
        </div>
      </header>

      {queue.length === 0 ? (
        <p className="muted empty">The queue is empty. Search for something to add.</p>
      ) : (
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
          <SortableContext items={entries.map((entry) => entry.key)} strategy={verticalListSortingStrategy}>
            <ol className="track-list">
              {entries.map((entry, index) => (
                <SortableRow key={entry.key} entry={entry} onRemove={() => onRemove(index)} />
              ))}
            </ol>
          </SortableContext>
        </DndContext>
      )}
    </section>
  );
}
