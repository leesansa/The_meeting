import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

interface Props<V> {
  label: string;
  options: { value: V; label: string }[];
  selected: V[];
  onChange: (selected: V[]) => void;
}

export default function MultiSelect<V extends string | number>({ label, options, selected, onChange }: Props<V>) {
  const id = useId();
  const details = useRef<HTMLDetailsElement>(null);
  const summary = useRef<HTMLElement>(null);
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const shown = options.filter((o) => o.label.toLowerCase().includes(needle));

  useEffect(() => {
    const closeOutside = (e: PointerEvent) => {
      if (!details.current!.contains(e.target as Node)) details.current!.open = false;
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, []);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Escape" && details.current!.open) {
      details.current!.open = false;
      summary.current!.focus();
    }
    // 목록 안의 입력칸에서 Enter를 누르면 바깥 검색 양식이 제출된다.
    if (e.key === "Enter" && e.target instanceof HTMLInputElement) e.preventDefault();
  }

  return (
    <div className="field">
      <span id={`${id}-label`}>{label}</span>
      <details
        className="multi"
        ref={details}
        onKeyDown={onKeyDown}
        onBlur={(e) => {
          if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false;
        }}
      >
        <summary className="input" ref={summary} aria-labelledby={`${id}-label ${id}-value`}>
          <span id={`${id}-value`}>{selected.length ? `${selected.length}개 선택` : "전체"}</span>
        </summary>
        <div className="multi-panel" role="group" aria-label={label}>
          <input
            className="input"
            aria-label={`${label} 찾기`}
            placeholder="찾기"
            autoComplete="off"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="multi-options">
            {shown.map((o) => (
              <label key={o.value}>
                <input
                  type="checkbox"
                  checked={selected.includes(o.value)}
                  onChange={(e) => onChange(e.target.checked ? [...selected, o.value] : selected.filter((v) => v !== o.value))}
                />
                {o.label}
              </label>
            ))}
            {!shown.length && <p className="muted">목록에 없습니다.</p>}
          </div>
        </div>
      </details>
    </div>
  );
}
