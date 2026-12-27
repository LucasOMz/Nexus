/**
 * Helpers de UI Material 3: ícones SVG, criação de elementos, snackbar,
 * diálogos/bottom sheets, formatação e estados vazios.
 * @module ui
 */

import { dicaParaErro, rotuloCampo } from "./erros.js";
import { LOCALE, LOCALE_NUMEROS, t } from "./idioma.js";

/** Conjunto de ícones em traço (24x24), sem dependências externas. */
const ICONS = {
  info: '<circle cx="12" cy="12" r="9"/><line x1="12" y1="11" x2="12" y2="16"/><circle cx="12" cy="8" r="1"/>',
  cartoes: '<rect x="3" y="3" width="7.5" height="7.5" rx="1.5"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.5"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.5"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.5"/>',
  lista: '<line x1="9" y1="6" x2="21" y2="6"/><line x1="9" y1="12" x2="21" y2="12"/><line x1="9" y1="18" x2="21" y2="18"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  dotsV: '<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>',
  upload: '<path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/><path d="M7 9l5-5 5 5"/><path d="M12 4v12"/>',
  tag: '<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
  building: '<path d="M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M16 9h2a2 2 0 0 1 2 2v10M3 21h18M8 7h4M8 11h4M8 15h4"/>',
  mapPin: '<path d="M12 21s-7-6.1-7-11a7 7 0 0 1 14 0c0 4.9-7 11-7 11Z"/><circle cx="12" cy="10" r="2.5"/>',
  modulos: '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
  recolher: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M16 10l-2 2 2 2"/>',
  colunas: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M15 4v16"/>',
  loja: '<path d="M3 9l1.5-5h15L21 9M3 9v11h18V9M3 9h18M9 20v-6h6v6"/>',
  transferir: '<path d="M7 10h13l-4-4M17 14H4l4 4"/>',
  alternar: '<path d="M16 3l4 4-4 4M20 7H4M8 21l-4-4 4-4M4 17h16"/>',
  sliders: '<path d="M4 6h9m4 0h3M4 12h3m4 0h9M4 18h11m4 0h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
  wallet: '<path d="M20 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0 0 4h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6"/><path d="M22 12h-5a2 2 0 0 0 0 4h5"/>',
  contract: '<path d="M12 21H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10l4 4v4M14 3v5h5M8 10h3m-3 4h2m-2 4h3m3 0 5-5 2 2-5 5-3 1Z"/>',
  certificado: '<path d="M13 21H5V3h10l4 4v4m-5-8v5h5M8 8h2m-2 4h4m-4 4h3"/><circle cx="17" cy="16" r="3"/><path d="m15 18-1 4 3-2 3 2-1-4"/>',
  software: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 8h18m-11 3-3 3 3 3m4-6 3 3-3 3"/>',
  loan: '<path d="M19 12V6H5v6m0 0h14l2 3v5H3v-5Zm4 4h6m-6-7 3-3 3 3"/>',
  printerMonitor: '<path d="M7 9V3h10v6M6 17H3V9h18v8h-3M6 14h12v7H6Zm1-2h2m2 5h5"/>',
  cube3d: '<path d="m12 2 9 5v10l-9 5-9-5V7Zm0 10 9-5M3 7l9 5v10M7.5 4.5l9 5"/>',
  plantas: '<path d="M3 21h18M5 21V8l7-5 7 5v13M9 21v-5h6v5M9 9h.01M15 9h.01M9 12h.01M15 12h.01"/>',
  integracoes: '<path d="m9 9 6 6m-8 2-2 2m13-14 2-2M3 21l2-2m5-6-3 3a2 2 0 0 1-3-3l3-3m7 4 3-3a2 2 0 0 0-3-3l-3 3m8-6-2 2"/>',
  chat: '<path d="M21 11.5a8.5 8.5 0 01-8.5 8.5H4l1.6-4.2a8.5 8.5 0 1115.4-4.3Z"/><path d="M8 9.5h9M8 13.5h6"/>',
  enviar: '<path d="M12 19V5m-6 6 6-6 6 6"/>',
  email: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
  dashboard: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  ativos: '<rect x="4" y="3" width="16" height="12" rx="2"/><path d="M4 15 2 19a1 1 0 0 0 1 2h18a1 1 0 0 0 1-2l-2-4M10 18h4"/>',
  produtos: '<path d="M3 5h18v5H3zm2 5v10h14V10m-10 4h6"/>',
  movimentacoes: '<path d="M7 16V4"/><path d="M3 8l4-4 4 4"/><path d="M17 8v12"/><path d="M21 16l-4 4-4-4"/>',
  manutencoes: '<path d="M21 5a6 6 0 0 1-7 8L7 20a2 2 0 1 1-3-3l7-7a6 6 0 0 1 8-7l-4 4 2 2Z"/>',
  scanner: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3z"/><path d="M21 17h-3"/><path d="M14 21h7"/>',
  relatorios: '<line x1="4" y1="20" x2="20" y2="20"/><rect x="6" y="12" width="3" height="8" rx="1"/><rect x="11" y="8" width="3" height="12" rx="1"/><rect x="16" y="4" width="3" height="16" rx="1"/>',
  calendario: '<rect x="3" y="5" width="18" height="16" rx="2"/><line x1="3" y1="10" x2="21" y2="10"/><line x1="8" y1="3" x2="8" y2="7"/><line x1="16" y1="3" x2="16" y2="7"/><circle cx="8.5" cy="14.5" r="1"/><circle cx="12" cy="14.5" r="1"/><circle cx="15.5" cy="14.5" r="1"/>',
  kanban: '<rect x="3" y="4" width="5" height="16" rx="1"/><rect x="10" y="4" width="5" height="10" rx="1"/><rect x="17" y="4" width="4" height="13" rx="1"/>',
  grade: '<rect x="3" y="4" width="18" height="16" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="3" y1="14" x2="21" y2="14"/><line x1="9" y1="4" x2="9" y2="20"/>',
  graficos: '<path d="M3 3v18h18"/><rect x="7" y="12" width="3" height="6"/><rect x="12" y="8" width="3" height="10"/><rect x="17" y="5" width="3" height="13"/>',
  timeline: '<line x1="4" y1="6" x2="14" y2="6"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="18" x2="10" y2="18"/>',
  arquivo: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11a1 1 0 001 1h12a1 1 0 001-1V8"/><line x1="10" y1="12" x2="14" y2="12"/>',
  download: '<path d="M12 3v12"/><path d="M7 11l5 5 5-5"/><path d="M4 21h16"/>',
  reporte: '<path d="M12 3 2 20h20L12 3z"/><line x1="12" y1="9" x2="12" y2="14"/><circle cx="12" cy="17" r="1"/>',
  grip: '<path d="M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01" stroke-width="3"/>',
  star: '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
  bell: '<path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/>',
  cadastros: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-3.5 3-6 6.5-6s6.5 2.5 6.5 6"/><circle cx="17.5" cy="9" r="2.5"/><path d="M15.5 13.5c2.7 0 6 1.5 6 6"/>',
  logout: '<path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4"/><path d="M16 17l5-5-5-5"/><line x1="21" y1="12" x2="9" y2="12"/>',
  menu: '<line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M19.1 4.9l-1.4 1.4M6.3 17.7l-1.4 1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z"/>',
  refresh: '<path d="M21 12a9 9 0 11-3-6.7"/><path d="M21 3v6h-6"/>',
  search: '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.5" y2="16.5"/>',
  add: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z"/>',
  trash: '<path d="M3 6h18"/><path d="M8 6V4a1 1 0 011-1h6a1 1 0 011 1v2"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/>',
  print: '<path d="M6 9V3h12v6"/><rect x="4" y="9" width="16" height="8" rx="2"/><path d="M6 14h12v7H6z"/>',
  qr: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3z"/><path d="M21 17h-3"/><path d="M14 21h7"/>',
  close: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  lanterna: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  teclado: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
  porta: '<path d="M5 21V4a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v17M3 21h18M15 12h.01"/>',
  abrir: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  tela: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  semSinal: '<path d="M2 2l20 20"/><path d="M8.5 16.5a5 5 0 0 1 7 0M5 13a10 10 0 0 1 5.2-2.8M19 13a10 10 0 0 0-2.3-1.7M2 8.8a15 15 0 0 1 4.2-2.6M22 8.8A15 15 0 0 0 10.7 5"/><circle cx="12" cy="20" r="1"/>',
  menos: '<line x1="5" y1="12" x2="19" y2="12"/>',
  foco: '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><circle cx="12" cy="12" r="2.5"/>',
  girar: '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>',
  camera: '<path d="M3 8a2 2 0 012-2h2l2-2h6l2 2h2a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><circle cx="12" cy="12.5" r="3.5"/>',
  download: '<path d="M12 3v12"/><path d="M6 11l6 6 6-6"/><path d="M4 21h16"/>',
  check: '<path d="M20 6L9 17l-5-5"/>',
  mais: '<circle cx="12" cy="5" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="12" cy="19" r="1.5"/>',
  seta: '<path d="M6 9l6 6 6-6"/>',
  setaDir: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  bandeira: '<path d="M4 21V4h13l-2 4 2 4H4"/>',
  paleta: '<circle cx="12" cy="12" r="9"/><circle cx="8.5" cy="9.5" r="1"/><circle cx="15.5" cy="9.5" r="1"/><circle cx="9" cy="15" r="1"/>',
  cursor: '<path d="M5 3l14 7.5-6.2 1.9L10 19z"/><path d="M13 12.6l5 5"/>',
  play: '<path d="M7 4.5v15l12-7.5z"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  chevL: '<path d="M15 18l-6-6 6-6"/>',
  chevR: '<path d="M9 18l6-6-6-6"/>',
  back: '<line x1="19" y1="12" x2="5" y2="12"/><path d="M12 19l-7-7 7-7"/>',
  doc: '<path d="M14 3H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V9z"/><path d="M14 3v6h6"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.5-7 8-7s8 3 8 7"/>',
  filter: '<path d="M4 5h16l-6 7v6l-4 2v-8z"/>',
  historico: '<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/>',
  plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  contagens: '<path d="M9 4h6a1 1 0 011 1v1H8V5a1 1 0 011-1z"/><path d="M8 5H6a1 1 0 00-1 1v13a1 1 0 001 1h12a1 1 0 001-1V6a1 1 0 00-1-1h-2"/><path d="M9 13l2 2 4-4"/>',
  down: '<path d="M12 5v14"/><polyline points="5 12 12 19 19 12"/>',
  up: '<path d="M12 19V5"/><polyline points="19 12 12 5 5 12"/>',
  chevron: '<polyline points="6 9 12 15 18 9"/>',
  swap: '<path d="M7 16V4"/><path d="M3 8l4-4 4 4"/><path d="M17 8v12"/><path d="M21 16l-4 4-4-4"/>',
  counter: '<path d="M8 20h8"/><path d="M12 20v-4"/><circle cx="12" cy="9" r="6"/>',
  home: '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
  settings: '<path d="M10 3h4l.7 2.5 2 .9L19 5l2 3.5-1.8 1.9v2.3l1.8 1.8L19 18l-2.3-.8-2 .9L14 21h-4l-.7-2.9-2-.9L5 18l-2-3.5 1.8-1.8v-2.3L3 8.5 5 5l2.3 1.4 2-.9Z"/><circle cx="12" cy="12" r="3"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.8"/><path d="M3 17l5-5 4 4 3-3 6 6"/>',
  server: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><line x1="7" y1="7.5" x2="7.01" y2="7.5"/><line x1="7" y1="16.5" x2="7.01" y2="16.5"/>',
  alerta: '<circle cx="12" cy="12" r="9"/><line x1="12" y1="7.5" x2="12" y2="13"/><circle cx="12" cy="16.5" r="1"/>',
  bloqueado: '<circle cx="12" cy="12" r="9"/><line x1="5.6" y1="5.6" x2="18.4" y2="18.4"/>',
  ampulheta: '<path d="M7 3h10M7 21h10"/><path d="M8 3v3.5a4 4 0 0 0 1.6 3.2L12 12l2.4-2.3A4 4 0 0 0 16 6.5V3"/><path d="M8 21v-3.5a4 4 0 0 1 1.6-3.2L12 12l2.4 2.3a4 4 0 0 1 1.6 3.2V21"/>',
  calendarioX: '<rect x="3" y="5" width="18" height="16" rx="2"/><line x1="3" y1="10" x2="21" y2="10"/><line x1="8" y1="3" x2="8" y2="7"/><line x1="16" y1="3" x2="16" y2="7"/><path d="M10 13.5l4 4M14 13.5l-4 4"/>',
  shield: '<path d="M12 3l8 3v6c0 5-3.4 8-8 9-4.6-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  wifi: '<path d="M5 12.55a11 11 0 0 1 14 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><path d="M12 20h.01"/>',
  antena: '<path d="M12 11v11"/><path d="M8 22h8"/><circle cx="12" cy="9" r="2"/><path d="M8.5 5.5a5 5 0 0 1 7 0"/><path d="M5.6 2.6a9 9 0 0 1 12.8 0"/>',
  switchRede: '<rect x="2" y="8" width="20" height="8" rx="2"/><path d="M6 12h.01M10 12h.01M14 12h.01M18 12h.01"/>',
  chip: '<path d="M7 2h7l5 5v13a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z"/><rect x="8.5" y="11" width="7" height="7" rx="1"/><path d="M12 11v7M8.5 14.5h7"/>',
  celular: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
  notebook: '<path d="M4 5h16v11H4z"/><path d="M2 19h20"/>',
  disco: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  tomada: '<path d="M9 2v6"/><path d="M15 2v6"/><path d="M6 8h12v4a6 6 0 0 1-12 0z"/><path d="M12 18v4"/>',
  bateria: '<rect x="2" y="7" width="18" height="10" rx="2"/><path d="M22 11v2"/><path d="M6 11h6"/>',
  telefone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.5c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/>',
  olho: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  olhoFechado: '<path d="M3 3l18 18"/><path d="M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.2M6.5 6.6C3.8 8.3 2 12 2 12s3.6 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  globo: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/>',
  cadeado: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
};

export function icon(name, size = 22) {
  const inner = ICONS[name] || "";
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${inner}</svg>`;
}

/**
 * Converte strings vazias em `null`.
 *
 * Formulários HTML mandam `""` para campos não preenchidos. Em campos opcionais
 * tipados (e-mail, número, data), isso gera erro de validação no backend.
 * @param {Record<string, unknown>} obj
 */
export function semVazios(obj) {
  const saida = {};
  for (const [chave, valor] of Object.entries(obj || {})) {
    saida[chave] = valor === "" ? null : valor;
  }
  return saida;
}

/** Cria um elemento DOM com atributos e filhos. */export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") { if (v != null && v !== false) node.className = v; }
    else if (k === "html") node.innerHTML = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    // Atributos BOOLEANOS (disabled, checked, required, selected, readonly…):
    // `setAttribute("disabled", false)` grava disabled="false" — e o HTML
    // considera o elemento desabilitado só pela PRESENÇA do atributo. Era por
    // isso que os botões de paginação dos Ativos nunca funcionavam.
    else if (v === false || v === undefined || v === null) node.removeAttribute(k);
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, v);
  }
  for (const c of children) {
    if (c == null) continue;
    node.append(c.nodeType ? c : document.createTextNode(c));
  }
  return node;
}

/**
 * Mostra um erro de forma útil.
 *
 * Erro de validação (com campos) abre um **diálogo** com o campo e o motivo —
 * a snackbar some rápido demais e não cabia a lista. Os demais viram snackbar.
 * @param {any} erro - ApiError (pode ter `campos`)
 * @param {string} [contexto] - o que se estava tentando fazer ("salvar o ativo")
 */
export function mostrarErro(erro, contexto = "") {
  const campos = erro?.campos || [];
  const mensagem = erro?.message || String(erro || t("Erro inesperado"));

  if (!campos.length) {
    toast(contexto ? `${t(contexto)}: ${t(mensagem)}` : mensagem);
    return;
  }

  const dica = dicaParaErro(campos.map((c) => c.original).join(" "));
  dialog({
    title: contexto ? t("Não foi possível {acao}", { acao: t(contexto) }) : t("Não foi possível concluir"),
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, t("O sistema recusou os dados abaixo:")),
      ...campos.map((c) => el("div", { class: "list-row" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, rotuloCampo(c.campo)),
          el("div", { class: "list-sub" }, c.mensagem),
        ),
      )),
      dica ? el("p", { style: "margin:14px 0 0;font-size:13px;color:var(--cor-aviso)" }, dica) : null,
      el("p", { class: "muted", style: "font-size:12px;margin:14px 0 0" },
        erro?.status ? t("Se o problema continuar, informe esta mensagem ao suporte (código {codigo}).", { codigo: erro.status })
          : t("Se o problema continuar, informe esta mensagem ao suporte.")),
    ),
    actions: [{ label: t("Entendi"), variant: "filled" }],
  });
}

let snackbarEl = null;
/**
 * Exibe uma Snackbar M3 com ação opcional (ex.: Repetir).
 *
 * Mensagens longas (erros de validação com vários campos) ficam mais tempo na
 * tela — antes elas sumiam antes de dar tempo de ler. Clicar dispensa.
 */
export function toast(message, actionLabel, actionFn, duration) {
  snackbarEl?.remove();
  const texto = t(String(message ?? ""));
  snackbarEl = el("div", { class: "snackbar", role: "status" }, texto);
  if (actionLabel && actionFn) {
    const b = el("button", {}, t(actionLabel));
    b.addEventListener("click", (ev) => { ev.stopPropagation(); actionFn(); snackbarEl?.remove(); });
    snackbarEl.append(b);
  }
  const fechar = el("button", { class: "snackbar-close", title: t("Fechar"), "aria-label": t("Fechar") }, "✕");
  fechar.addEventListener("click", () => snackbarEl?.remove());
  snackbarEl.append(fechar);
  snackbarEl.addEventListener("click", () => snackbarEl?.remove());
  document.body.append(snackbarEl);
  // Tempo proporcional ao tamanho: ~4s para textos curtos, até 14s nos longos.
  const tempo = duration ?? Math.min(14000, Math.max(4500, 3500 + texto.length * 90));
  const este = snackbarEl; // o relógio de um aviso antigo não pode apagar o novo
  setTimeout(() => este.remove(), tempo);
}

/** Abre um diálogo M3 (bottom sheet no mobile). */
export function dialog({ title, body, actions = [], wide = false, fixa = false }) {
  const overlay = el("div", { class: "overlay" });
  const actionsHtml = el("div", { class: "dialog-actions" });
  const dlg = el("div", { class: "dialog" + (wide ? " wide" : "") },
    el("h2", {}, title),
    el("div", { class: "dialog-body" }, body),
    actionsHtml,
  );
  overlay.append(dlg);
  document.body.append(overlay);

  const close = () => overlay.remove();
  // `fixa`: um clique fora não joga fora o que a pessoa está montando.
  if (!fixa) overlay.addEventListener("click", (e) => { if (e.target === overlay) close(); });
  for (const a of actions) {
    // `elemento` permite passar um botão já montado — usado quando o botão
    // precisa ficar desabilitado até o formulário ser preenchido.
    if (a.elemento) {
      actionsHtml.append(a.elemento);
      continue;
    }
    const btn = el("button", { class: "btn " + (a.variant || "text"), onclick: () => { a.onClick ? a.onClick(close) : close(); } }, t(a.label));
    actionsHtml.append(btn);
  }
  return { overlay, dlg, close };
}

/** Confirmação destrutiva via Bottom Sheet / Dialog. Retorna Promise<boolean>. */
export function confirmSheet(title, message, { confirmLabel = "Confirmar", cancelLabel = "Cancelar", danger = true } = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (v) => { if (!settled) { settled = true; resolve(v); } };
    dialog({
      title,
      body: el("p", { class: "muted" }, message),
      actions: [
        { label: cancelLabel, variant: "text", onClick: (c) => { c(); done(false); } },
        { label: confirmLabel, variant: danger ? "danger" : "filled", onClick: (c) => { c(); done(true); } },
      ],
    });
  });
}

/** Estado vazio padrão. */
export function emptyState(iconName, title, text) {
  return el("div", { class: "empty", html: `${icon(iconName, 72)}<h3>${title}</h3><p>${text || ""}</p>` });
}

/** Skeleton de carregamento. */
export function skeleton(rows = 5) {
  const wrap = el("div", { class: "card" });
  for (let i = 0; i < rows; i++) {
    wrap.append(el("div", { class: "skeleton", style: `height:18px;margin:10px 0;width:${90 - (i * 7)}%` }));
  }
  return wrap;
}

/** Formata data ISO. */
export function fmtDate(iso, withTime = false) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return "—";
  return d.toLocaleDateString(LOCALE, withTime ? { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" } : { day: "2-digit", month: "2-digit", year: "numeric" });
}

let valoresOcultos = false;
/** Desenha com os valores em dinheiro trocados por "R$ •••" (o modo TV fica à vista de todos). */
export function desenharSemValores(ocultar, desenhar) {
  valoresOcultos = ocultar;
  try { return desenhar(); } finally { valoresOcultos = false; }
}
/** O mesmo para um texto que já vem pronto do servidor. */
export const textoSemValores = (texto) => (valoresOcultos ? texto.replace(/R\$\s?[\d.,]+/g, "R$ •••") : texto);

/** Formata valor monetário. */
export function fmtMoney(v, casas = 2) {
  if (v === null || v === undefined || v === "") return "—";
  if (valoresOcultos) return "R$ •••";
  return Number(v).toLocaleString(LOCALE_NUMEROS, { style: "currency", currency: "BRL", minimumFractionDigits: casas, maximumFractionDigits: casas });
}

/**
 * Versão CURTA do valor monetário, para caber nos gráficos.
 *
 * Com milhares de ativos, o total por categoria passa de milhões e o texto
 * completo ("R$ 12.345.678,90") escapava da caixa do gráfico. Aqui vira
 * "R$ 12,3 mi" — o número exato continua disponível no tooltip da barra.
 */
export function fmtMoneyCurto(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (valoresOcultos) return "R$ •••";
  const n = Number(v) || 0;
  const abs = Math.abs(n);
  const casas = (x) => x.toLocaleString(LOCALE_NUMEROS, { maximumFractionDigits: 1 });
  if (abs >= 1e9) return `R$ ${casas(n / 1e9)} ${t("bi")}`;
  if (abs >= 1e6) return `R$ ${casas(n / 1e6)} ${t("mi")}`;
  if (abs >= 1e4) return `R$ ${casas(n / 1e3)} ${t("mil")}`;
  return fmtMoney(n);
}

export const STATUS_LABEL = {
  estoque: t("Em estoque"), reservado: t("Reservado"), em_uso: t("Em uso"),
  manutencao: t("Manutenção"), descartado: t("Descartado"), emprestado: t("Emprestado"),
};

/** Badge de status de ativo. */
export function statusBadge(status) {
  return `<span class="badge ${status}"><span class="dot"></span>${STATUS_LABEL[status] || status}</span>`;
}

/**
 * Abre uma janela da barra superior logo abaixo do botão que a abriu, com a
 * borda direita alinhada à dele: os controles ficam no canto direito, e a
 * janela acompanha o botão em vez de abrir no fim da barra. Nunca sai da tela.
 */
export function alinharAoBotao(janela, botao, ancora, folga = 8) {
  const caixa = ancora.getBoundingClientRect();
  const alvo = botao.getBoundingClientRect();
  const largura = janela.offsetWidth;
  const esquerda = Math.min(Math.max(alvo.right - largura, 8), window.innerWidth - largura - 8);
  janela.style.left = `${Math.max(esquerda, 8) - caixa.left}px`;
  janela.style.right = "auto";
  janela.style.top = `${alvo.bottom - caixa.top + folga}px`;
}
