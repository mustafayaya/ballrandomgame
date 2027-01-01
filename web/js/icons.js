// Chunky outlined icons, drawn for this game.
const S = 'stroke="#14101f" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"';
const art = {
  coin: `<circle cx="16" cy="16" r="12.5" fill="#ffc53d" ${S}/><circle cx="16" cy="16" r="8" fill="none" stroke="#d98f1c" stroke-width="2"/><path d="M9 12a8 8 0 0 1 6-5" stroke="#fff6cf" stroke-width="2.6" fill="none" stroke-linecap="round"/>`,
  balls: `<circle cx="11" cy="20" r="8" fill="#ff8fb4" ${S}/><circle cx="21" cy="20" r="8" fill="#8ac8ff" ${S}/><circle cx="16" cy="11" r="8" fill="#ffc53d" ${S}/><circle cx="13.5" cy="8.5" r="2" fill="#fff"/>`,
  clock: `<circle cx="16" cy="17" r="11.5" fill="#fff" ${S}/><path d="M16 10v7l5 3" fill="none" ${S}/><path d="M12 3h8" ${S}/><circle cx="16" cy="17" r="1.6" fill="#f283a9"/>`,
  weight: `<circle cx="16" cy="8" r="4.5" fill="none" stroke="#14101f" stroke-width="6"/><circle cx="16" cy="8" r="4.5" fill="none" stroke="#c9c2e6" stroke-width="2"/><path d="M8 12h16l4 16H4z" fill="#8f86b8" ${S}/><path d="M11 16l-1.5 7" stroke="#d9d3f3" stroke-width="2.6" stroke-linecap="round"/>`,
  star: `<path d="M16 3l4 8.3 9 1.2-6.6 6.3 1.7 9L16 23.4 7.9 27.8l1.7-9L3 12.5l9-1.2z" fill="#8bea8e" ${S}/><path d="M13 12l2-4" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>`,
  bucket: `<path d="M5 10h22l-3 18H8z" fill="#8df0d8" ${S}/><ellipse cx="16" cy="10" rx="11" ry="4" fill="#3c8f86" ${S}/><path d="M11 17l1 7" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/>`,
  gift: `<rect x="5" y="14" width="22" height="14" rx="2" fill="#f283a9" ${S}/><rect x="3" y="9" width="26" height="7" rx="2" fill="#ff9fc0" ${S}/><path d="M14 9h4v19h-4z" fill="#ffd25e" ${S}/><path d="M16 9c-7 0-8-6-4-6 3 0 4 6 4 6s1-6 4-6c4 0 3 6-4 6z" fill="#ffd25e" ${S}/>`,
  peg: `<circle cx="16" cy="16" r="12" fill="#ffd25e" ${S}/><path d="M16 10v12M10 16h12" stroke="#14101f" stroke-width="3.5" stroke-linecap="round"/>`,
  trophy: `<path d="M8 8H4c0 6 3 8 6 8M24 8h4c0 6-3 8-6 8" fill="none" ${S}/><path d="M8 4h16v8c0 6-4 9-8 9s-8-3-8-9z" fill="#ffd25e" ${S}/><path d="M13 21h6v3h3v4H10v-4h3z" fill="#d98f1c" ${S}/><path d="M12 8v4" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/>`,
  podium: `<path d="M11 10h10v18H11z" fill="#ffd25e" ${S}/><path d="M2 17h9v11H2z" fill="#d6d9ea" ${S}/><path d="M21 20h9v8h-9z" fill="#e39a5c" ${S}/><path d="M16 14v6" ${S}/>`,
  sound: `<path d="M4 12h6l7-7v22l-7-7H4z" fill="#fff" ${S}/><path d="M21 11c3 3 3 7 0 10M25 7c5 5 5 13 0 18" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round"/>`,
  mute: `<path d="M4 12h6l7-7v22l-7-7H4z" fill="#fff" ${S}/><path d="M21 12l8 8M29 12l-8 8" stroke="#ff8fb4" stroke-width="3.4" stroke-linecap="round"/>`,
  pause: `<path d="M8 6h6v20H8zM18 6h6v20h-6z" fill="#fff" ${S}/>`,
  play: `<path d="M9 5l18 11L9 27z" fill="#fff" ${S}/>`,
  close: `<path d="M8 8l16 16M24 8L8 24" stroke="#fff" stroke-width="5" stroke-linecap="round"/>`,
  bell: `<path d="M6 23c3-3 2-6 3-11 1-4 4-6 7-6s6 2 7 6c1 5 0 8 3 11z" fill="#ffd25e" ${S}/><path d="M13 26c1 3 5 3 6 0z" fill="#d98f1c" ${S}/>`,
};
export const icon = (name) => `<svg viewBox="0 0 32 32" aria-hidden="true">${art[name] ?? art.bell}</svg>`;
export const fillIcons = (root = document) => root.querySelectorAll('[data-icon]').forEach((el) => { el.innerHTML = icon(el.dataset.icon); });
