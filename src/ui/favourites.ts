import type { PlaceRecord } from '../data/types';
import type { Favourites } from './favourites-store';
import { renderPlaceMapLinks } from './place-detail';

export const FAVOURITES_NOTICE = '즐겨찾기는 이 브라우저에만 저장되며 기기 간에 동기화되지 않습니다. 브라우저 데이터를 삭제하면 즐겨찾기도 사라집니다.';
const READ_FAILURE = '즐겨찾기를 불러오지 못했습니다. 브라우저의 저장소 설정을 확인한 뒤 새로고침해 주세요.';

export function renderFavourites(
  container: HTMLElement,
  places: readonly PlaceRecord[],
  store: Favourites,
  onSelect: (id: string) => void,
): () => void {
  const section = document.createElement('details');
  section.className = 'favourites';
  const summary = document.createElement('summary');
  const notice = document.createElement('p');
  notice.className = 'favourites-notice';
  notice.textContent = FAVOURITES_NOTICE;
  const list = document.createElement('ul');
  list.className = 'favourites-list';
  const empty = document.createElement('p');
  empty.textContent = store.readable ? '저장한 곳이 없습니다. 상세 화면에서 즐겨찾기에 추가해 보세요.' : READ_FAILURE;
  section.append(summary, notice, list, empty);
  container.replaceChildren(section);
  const byId = new Map(places.map((place) => [place.id, place]));
  // Reuse surviving rows so detail dismissal can restore the original button's focus.
  const rows = new Map<string, HTMLLIElement>();
  const refresh = (): void => {
    const ids = store.ids();
    summary.textContent = `내 즐겨찾기 (${ids.length})`;
    empty.hidden = ids.length > 0;
    for (const id of rows.keys()) {
      if (!ids.includes(id)) rows.delete(id);
    }
    const focused = list.contains(document.activeElement) ? document.activeElement as HTMLElement : null;
    const next = ids.flatMap((id) => {
      const place = byId.get(id);
      if (!place) return [];
      let row = rows.get(id);
      if (!row) {
        row = document.createElement('li');
        row.className = 'favourite-place';
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'favourite-open';
        button.textContent = place.name;
        button.addEventListener('click', () => { onSelect(id); });
        const address = document.createElement('p');
        address.textContent = place.address;
        const links = renderPlaceMapLinks(place);
        links.querySelectorAll('a').forEach((link) => {
          link.setAttribute('aria-label', `${place.name} · ${link.textContent}`);
        });
        row.append(button, address, links);
        rows.set(id, row);
      }
      return [row];
    });
    list.replaceChildren(...next);
    // A remote refresh can run while a row holds focus, and replaceChildren drops it: put it back
    // on the surviving control, or on the summary when its row went away.
    if (focused && document.activeElement !== focused) (list.contains(focused) ? focused : summary).focus();
  };
  refresh();
  return refresh;
}

const activeToggleSync = new WeakMap<Favourites, () => void>();

export function renderFavouriteToggle(
  container: HTMLElement,
  id: string,
  store: Favourites,
  onChange: () => void,
): void {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'favourite-toggle';
  const status = document.createElement('p');
  status.className = 'favourite-status';
  status.setAttribute('role', 'status');
  let saved = store.has(id);
  const refresh = (): void => {
    const next = store.has(id);
    if (next !== saved) status.textContent = '';
    saved = next;
    button.textContent = saved ? '즐겨찾기 해제' : '즐겨찾기 추가';
  };
  // Another tab may change this bookmark while the detail is open; the label must match what a
  // click will do. The panel gives actions no teardown, so a detached button ends its own subscription.
  // Only one detail is open at a time, so a new toggle replaces the store's previous subscription.
  activeToggleSync.get(store)?.();
  const stop = store.subscribe(() => {
    if (!button.isConnected) { stop(); return; }
    refresh();
  });
  activeToggleSync.set(store, stop);
  button.disabled = !store.readable;
  if (!store.readable) status.textContent = READ_FAILURE;
  button.addEventListener('click', () => {
    if (!store.toggle(id)) {
      status.textContent = '변경 내용을 저장하지 못했습니다. 브라우저의 저장소 설정을 확인한 뒤 다시 시도해 주세요.';
      return;
    }
    refresh();
    status.textContent = store.has(id) ? '즐겨찾기에 추가했습니다.' : '즐겨찾기를 해제했습니다.';
    onChange();
  });
  refresh();
  const notice = document.createElement('p');
  notice.className = 'favourites-notice';
  notice.textContent = FAVOURITES_NOTICE;
  container.append(button, status, notice);
}
