// Покадровая прокрутка главной: одно движение колеса или нажатие клавиши листает ровно один экран.
(() => {
  const main = document.querySelector('[data-testid="stMain"]');  // прокручивается не окно, а этот блок Streamlit
  if (!main) return;
  if (window.__landingCleanup) window.__landingCleanup();  // страница открыта повторно: снимаем прежние обработчики

  const LOCK_MS = 900;  // пока идет анимация, новые движения колеса игнорируем (у тачпада длинная инерция)
  let locked = false;

  // dir: +1 вниз, -1 вверх. Возвращает true, если прокрутку взяли на себя.
  const go = (dir) => {
    const frames = [...document.querySelectorAll('.lp section')];
    if (!frames.length) return false;  // мы не на главной
    const tops = frames.map((frame) => frame.getBoundingClientRect().top);
    let current = 0;
    tops.forEach((top, i) => { if (Math.abs(top) < Math.abs(tops[current])) current = i; });
    // кадр не помещается в окно (маленький экран): не мешаем обычной прокрутке, иначе низ кадра не прочитать
    if (frames[current].offsetHeight > window.innerHeight + 4) return false;

    if (dir < 0 && tops[current] < -4) {
      frames[current].scrollIntoView({ behavior: 'smooth' });  // из подвала возвращаемся к последнему кадру
    } else if (frames[current + dir]) {
      frames[current + dir].scrollIntoView({ behavior: 'smooth' });
    } else if (dir > 0) {
      main.scrollTo({ top: main.scrollHeight, behavior: 'smooth' });  // после последнего кадра показываем подвал
    }
    return true;
  };

  const step = (dir, event) => {
    if (locked) { event.preventDefault(); return; }
    if (!go(dir)) return;
    event.preventDefault();
    locked = true;
    setTimeout(() => { locked = false; }, LOCK_MS);
  };

  const onWheel = (event) => { if (Math.abs(event.deltaY) >= 4) step(Math.sign(event.deltaY), event); };
  const KEYS = { ArrowDown: 1, PageDown: 1, ' ': 1, ArrowUp: -1, PageUp: -1 };
  const onKey = (event) => { if (KEYS[event.key] && !/INPUT|TEXTAREA/.test(event.target.tagName)) step(KEYS[event.key], event); };

  main.addEventListener('wheel', onWheel, { passive: false });
  window.addEventListener('keydown', onKey);
  window.__landingCleanup = () => {
    main.removeEventListener('wheel', onWheel);
    window.removeEventListener('keydown', onKey);
  };
})();
