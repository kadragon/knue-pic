import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SAMPLE_DATASET } from '../data/fixtures/sample-dataset';
import { bootstrap } from './bootstrap';
import { renderPageMap } from '../map/place-map';

const key = 'knue-pick:favourites:v1';
// Node's global storage can shadow jsdom's window getter. Use a fresh browser realm.
let storageFrame: HTMLIFrameElement;
beforeEach(() => {
  storageFrame = document.createElement('iframe');
  document.body.append(storageFrame);
  const storage = storageFrame.contentWindow!.localStorage;
  vi.spyOn(window, 'localStorage', 'get').mockReturnValue(storage);
});

afterEach(() => {
  storageFrame.contentWindow!.localStorage.clear();
  vi.restoreAllMocks();
  storageFrame.remove();
  history.replaceState(null, '', location.pathname);
  document.body.replaceChildren();
});
async function mount(id?: string): Promise<HTMLElement> {
  history.replaceState(null, '', location.pathname + (id ? `#place=${id}` : ''));
  const root = document.createElement('div');
  document.body.append(root);
  await bootstrap(root, {
    load: () => Promise.resolve(SAMPLE_DATASET),
    renderMap: (container, places, options) => renderPageMap(container, places, {
      ...options, loadApi: () => Promise.reject(new Error('blocked')),
    }),
  });
  await Promise.resolve();
  return root;
}
function click(root: HTMLElement, selector: string): HTMLButtonElement {
  const button = root.querySelector<HTMLButtonElement>(selector);
  expect(button).not.toBeNull();
  button!.focus();
  button!.click();
  return button!;
}

describe('favourites in the page', () => {
  it('adds from detail, keeps focus, removes, and explains persistence', async () => {
    const place = SAMPLE_DATASET.places[0]!;
    const root = await mount(place.id);
    const button = click(root, '.favourite-toggle');
    expect(button.textContent).toBe('즐겨찾기 해제');
    expect(document.activeElement).toBe(button);
    expect(JSON.parse(window.localStorage.getItem(key)!)).toEqual([place.id]);
    expect(root.querySelectorAll('.favourite-place')).toHaveLength(1);
    expect(root.textContent).toContain('기기 간에 동기화되지 않습니다');
    expect(root.textContent).toContain('브라우저 데이터를 삭제하면');
    button.click();
    expect(button.textContent).toBe('즐겨찾기 추가');
    expect(root.querySelectorAll('.favourite-place')).toHaveLength(0);
  });
  it('opens saved places and map links with maps blocked, ignoring missing IDs', async () => {
    const places = SAMPLE_DATASET.places.slice(0, 2);
    window.localStorage.setItem(key, JSON.stringify([...places.map((place) => place.id), 'gone']));
    const root = await mount();
    expect(root.querySelector('.shell-map-note')).not.toBeNull();
    expect(root.querySelectorAll('.favourite-place')).toHaveLength(2);
    expect(root.querySelector('.favourite-place a')?.getAttribute('href')).toMatch(/^https:/);
    const opener = click(root, '.favourite-open');
    expect(location.hash).toBe(`#place=${places[0]!.id}`);
    expect(root.querySelector('.place-detail-name')?.textContent).toBe(places[0]!.name);
    expect(root.querySelector<HTMLElement>('.favourites-slot')?.hidden).toBe(true);
    click(root, '.detail-panel-back');
    expect(document.activeElement).toBe(opener);
    expect(root.querySelector<HTMLElement>('.favourites-slot')?.hidden).toBe(false);
  });
  it('returns focus to favourites after removing the row that opened detail', async () => {
    window.localStorage.setItem(key, JSON.stringify([SAMPLE_DATASET.places[0]!.id]));
    const root = await mount();
    root.querySelector('details')!.open = true;
    click(root, '.favourite-open');
    click(root, '.favourite-toggle');
    click(root, '.detail-panel-back');
    expect(document.activeElement).toBe(root.querySelector('.favourites summary'));
  });
  it('names each saved map destination with its place and uses action button semantics', async () => {
    const place = SAMPLE_DATASET.places[0]!;
    window.localStorage.setItem(key, JSON.stringify([place.id]));
    const root = await mount(place.id);
    expect(root.querySelector('.favourite-place a')?.getAttribute('aria-label')).toContain(place.name);
    expect(root.querySelector('.favourite-toggle')?.hasAttribute('aria-pressed')).toBe(false);
  });
  it('reflects a change made in another tab in the list and the open toggle', async () => {
    const place = SAMPLE_DATASET.places[0]!;
    const root = await mount(place.id);
    expect(root.querySelectorAll('.favourite-place')).toHaveLength(0);
    window.localStorage.setItem(key, JSON.stringify([place.id]));
    window.dispatchEvent(new StorageEvent('storage', { key, storageArea: window.localStorage }));
    expect(root.querySelectorAll('.favourite-place')).toHaveLength(1);
    expect(root.querySelector('.favourite-toggle')?.textContent).toBe('즐겨찾기 해제');
    window.localStorage.setItem(key, '[]');
    window.dispatchEvent(new StorageEvent('storage', { key, storageArea: window.localStorage }));
    expect(root.querySelectorAll('.favourite-place')).toHaveLength(0);
    expect(root.querySelector('.favourite-toggle')?.textContent).toBe('즐겨찾기 추가');
  });
  it('keeps focus on a favourite row when another tab changes the list, else moves it to the summary', async () => {
    const [a, b] = SAMPLE_DATASET.places;
    window.localStorage.setItem(key, JSON.stringify([a!.id, b!.id]));
    const root = await mount();
    root.querySelector('details')!.open = true;
    const opener = root.querySelector<HTMLButtonElement>('.favourite-open')!;
    opener.focus();
    window.localStorage.setItem(key, JSON.stringify([a!.id]));
    window.dispatchEvent(new StorageEvent('storage', { key, storageArea: window.localStorage }));
    expect(document.activeElement).toBe(opener);
    window.localStorage.setItem(key, JSON.stringify([b!.id]));
    window.dispatchEvent(new StorageEvent('storage', { key, storageArea: window.localStorage }));
    expect(document.activeElement).toBe(root.querySelector('.favourites summary'));
  });
  it('clears a local confirmation when another tab reverses the change', async () => {
    const root = await mount(SAMPLE_DATASET.places[0]!.id);
    const button = click(root, '.favourite-toggle');
    const status = root.querySelector('.favourite-status')!;
    expect(status.textContent).toContain('추가했습니다');

    window.localStorage.setItem(key, JSON.stringify(SAMPLE_DATASET.places.slice(0, 2).map((p) => p.id)));
    window.dispatchEvent(new StorageEvent('storage', { key, storageArea: window.localStorage }));
    expect(status.textContent).toContain('추가했습니다');

    window.localStorage.setItem(key, '[]');
    window.dispatchEvent(new StorageEvent('storage', { key, storageArea: window.localStorage }));

    expect(button.textContent).toBe('즐겨찾기 추가');
    expect(status.textContent).toBe('');
  });

  it('reports write failure without changing the button or list', async () => {
    const root = await mount(SAMPLE_DATASET.places[0]!.id);
    vi.spyOn(Object.getPrototypeOf(window.localStorage) as Storage, 'setItem').mockImplementation(() => { throw new Error('quota'); });
    const button = click(root, '.favourite-toggle');
    expect(button.textContent).toBe('즐겨찾기 추가');
    expect(root.querySelectorAll('.favourite-place')).toHaveLength(0);
    expect(root.querySelector('.favourite-status')?.textContent).toContain('저장하지 못했습니다');
  });
});
