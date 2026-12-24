import { PLATFORM_LABELS, type Channel, type Person, type Platform, type SearchRequest } from "../api";
import MultiSelect from "./MultiSelect";

export interface SearchOptions {
  people: Person[];
  channels: Pick<Channel, "id" | "platform" | "name">[];
}

interface Props {
  options?: SearchOptions;
  form: SearchRequest;
  onChange: (form: SearchRequest) => void;
  onSearch: () => void;
  searching: boolean;
}

const PLATFORMS = (Object.keys(PLATFORM_LABELS) as Platform[])
  .map((value) => ({ value, label: PLATFORM_LABELS[value] }));

export default function Filters({ options, form, onChange, onSearch, searching }: Props) {
  const set = (change: Partial<SearchRequest>) => onChange({ ...form, ...change });

  return (
    // noValidate: 브라우저의 말풍선 대신 화면의 안내를 보여준다.
    <form className="filters" noValidate onSubmit={(e) => { e.preventDefault(); onSearch(); }}>
      <div className="filters-keyword">
        <input
          className="input"
          aria-label="키워드"
          placeholder="키워드로 찾기"
          autoComplete="off"
          maxLength={200}
          value={form.keyword}
          onChange={(e) => set({ keyword: e.target.value })}
        />
        <button className="btn">{searching ? "검색 중" : "검색"}</button>
      </div>
      <div className="filters-more">
        <label className="field">
          사람
          <select
            className="input"
            value={form.person_id ?? ""}
            onChange={(e) => set({ person_id: e.target.value ? Number(e.target.value) : null })}
          >
            <option value="">전체</option>
            {options?.people.map((p) => <option key={p.id} value={p.id}>{`${p.name} (${p.email})`}</option>)}
          </select>
        </label>
        <label className="field">
          시작일
          <input className="input" type="date" max="9999-12-31" value={form.start} onChange={(e) => set({ start: e.target.value })} />
        </label>
        <label className="field">
          종료일
          <input className="input" type="date" max="9999-12-31" value={form.end} onChange={(e) => set({ end: e.target.value })} />
        </label>
        <MultiSelect label="플랫폼" options={PLATFORMS} selected={form.platforms} onChange={(platforms) => set({ platforms })} />
        <MultiSelect
          label="채널"
          options={(options?.channels ?? []).map((c) => ({ value: c.id, label: `${PLATFORM_LABELS[c.platform]} #${c.name}` }))}
          selected={form.channel_ids}
          onChange={(channel_ids) => set({ channel_ids })}
        />
      </div>
    </form>
  );
}
