/* Visão por departamento ---------------------------------------------------
   Cada departamento é uma sala em 3D, com mesas, computadores, impressoras e
   a infraestrutura de rede dela. As salas chegam já encaixadas no andar
   (ret em metros: x/y no plano, w/h de largura e fundo).
   -------------------------------------------------------------------------- */

import * as THREE from '../three.module.js';
import { OrbitControls } from '../addons/OrbitControls.js';
import { RoomEnvironment } from '../addons/RoomEnvironment.js';
import { buildModel, material as M } from './models.js';
import { plural, t, tServidor } from '../../js/idioma.js';

const PALETA = ['#4f86e8', '#1f9d6a', '#e09a2f', '#8f63d2', '#e0626b', '#1aa9c2', '#cf6a9b', '#6f9a35', '#c4733a', '#5468c4'];
const PAREDE = 1.1;
const ESPESSURA = 0.12;
const MARGEM = 0.55;
const CELULA = { w: 1.75, d: 2.05 };
const SITUACAO = { ok: '#22c55e', toner: '#f59e0b', sem_resposta: '#ef4444' };
const TETO = new Set(['ap', 'camera', 'projector']);
const CHAO = new Set(['rack', 'server', 'switch', 'router', 'firewall', 'nobreak', 'antenna']);
// Equipamentos de rede pequenos ficam sobre um móvel baixo.
const SOBRE_MOVEL = new Set(['switch', 'router', 'firewall']);
const ESTACAO = new Set(['desktop', 'notebook']);
const ROTULO = { ap: 'Access point', camera: t("Câmera"), projector: t("Projetor") };

const prototipos = new Map();
function modelo(tipo) {
  if (!prototipos.has(tipo)) {
    const m = buildModel(tipo);
    // Os anéis animados do modelo original não são copiados pelo clone.
    delete m.userData.pulseRings;
    prototipos.set(tipo, m);
  }
  return prototipos.get(tipo).clone(true);
}

const corDe = (id) => PALETA[Math.abs(Number(id) || 0) % PALETA.length];
const escuro = () => document.documentElement.getAttribute('data-theme') === 'dark';

function textoSeguro(t) {
  const span = document.createElement('span');
  span.textContent = t ?? '';
  return span;
}

/**
 * Cria a vista. O elemento (`vista.el`) pode ser movido entre containers sem
 * perder o contexto WebGL; `mostrar` só reconstrói a cena quando os dados mudam.
 */
export function criarVistaDepartamentos({ aoSelecionarSala, aoSelecionarAtivo }) {
  const el = document.createElement('div');
  el.className = 'map3d';
  const canvas = document.createElement('canvas');
  canvas.className = 'map3d-canvas';
  const rotulos = document.createElement('div');
  rotulos.className = 'map3d-rotulos';
  const dica = document.createElement('div');
  dica.className = 'map3d-dica';
  dica.hidden = true;
  el.append(canvas, rotulos, dica);

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMappingExposure = 0.9;
  renderer.setClearColor(0x000000, 0);

  const cena = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  const ambiente = pmrem.fromScene(new RoomEnvironment(), 0.04);
  cena.environment = ambiente.texture;
  cena.environmentIntensity = 0.35;
  pmrem.dispose();

  const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 600);
  camera.position.set(20, 22, 20);
  const controles = new OrbitControls(camera, canvas);
  controles.enableDamping = true;
  controles.dampingFactor = 0.08;
  controles.maxPolarAngle = Math.PI / 2 - 0.12;
  controles.minDistance = 2.5;
  controles.maxDistance = 160;
  controles.zoomToCursor = true;
  controles.screenSpacePanning = false;
  controles.addEventListener('start', () => { voo = null; });

  const ceu = new THREE.HemisphereLight(0xffffff, 0xb9c4bd, 0.85);
  const sol = new THREE.DirectionalLight(0xfff3e0, 1.7);
  sol.castShadow = true;
  sol.shadow.mapSize.set(2048, 2048);
  sol.shadow.bias = -0.0004;
  sol.shadow.normalBias = 0.03;
  const preenchimento = new THREE.DirectionalLight(0xe8f1ff, 0.35);
  cena.add(ceu, sol, sol.target, preenchimento);

  const conteudo = new THREE.Group();
  cena.add(conteudo);

  let chave = '';
  let salas = [];
  let limites = { x: 0, y: 0, w: 20, h: 14 };
  let selecionada = null;
  let destaque = null;
  let voo = null;
  let raf = 0;
  let vivo = true;
  const clicaveis = [];
  const molduras = new Map();   // sala -> moldura de seleção
  const ativos = new Map();     // ativo -> {objeto, sala, titulo}
  const etiquetas = [];         // {div, pos}
  const animados = [];          // halos e anéis que pulsam
  const pino = criarPino();
  cena.add(pino);

  // --- Tamanho --------------------------------------------------------------
  function redimensionar() {
    const w = el.clientWidth || 1;
    const h = el.clientHeight || 1;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  const observador = new ResizeObserver(redimensionar);
  observador.observe(el);

  // --- Construção -----------------------------------------------------------
  function limpar() {
    conteudo.traverse((o) => {
      if (o.isMesh && !o.geometry?.userData?.shared && o.userData.proprio) o.geometry.dispose();
    });
    conteudo.clear();
    clicaveis.length = 0;
    molduras.clear();
    ativos.clear();
    animados.length = 0;
    etiquetas.length = 0;
    rotulos.replaceChildren();
  }

  function malha(geo, mat, x, y, z) {
    const m = new THREE.Mesh(geo, mat);
    m.position.set(x, y, z);
    m.castShadow = true;
    m.receiveShadow = true;
    m.userData.proprio = true;
    return m;
  }

  function construir(lista, camadas) {
    limpar();
    salas = lista;
    const tema = escuro();
    const b = limites = calcularLimites(lista);

    // Laje do andar
    const laje = malha(new THREE.BoxGeometry(b.w + 2, 0.35, b.h + 2),
      M(tema ? '#253041' : '#d5dbe1', { roughness: 0.9, metalness: 0 }), b.x + b.w / 2, -0.175, b.y + b.h / 2);
    laje.castShadow = false;
    conteudo.add(laje);

    for (const s of lista) construirSala(s, camadas, tema);

    // Sombra cobrindo o andar inteiro
    const cx = b.x + b.w / 2, cz = b.y + b.h / 2, raio = Math.hypot(b.w, b.h) / 2 + 4;
    sol.position.set(cx + raio * 0.6, raio * 1.4, cz + raio * 0.9);
    sol.target.position.set(cx, 0, cz);
    Object.assign(sol.shadow.camera, { left: -raio, right: raio, top: raio, bottom: -raio, near: 1, far: raio * 4 });
    sol.shadow.camera.updateProjectionMatrix();
    preenchimento.position.set(cx - raio, raio, cz - raio);
  }

  function construirSala(s, camadas, tema) {
    const r = s.ret;
    const cor = new THREE.Color(corDe(s.id));
    const piso = cor.clone().lerp(new THREE.Color(tema ? '#1c2633' : '#ffffff'), tema ? 0.8 : 0.58);
    const grupo = new THREE.Group();
    grupo.userData.sala = s.id;

    // Piso da sala
    const chao = malha(new THREE.BoxGeometry(r.w - 0.1, 0.06, r.h - 0.1),
      M('#' + piso.getHexString(), { roughness: 0.85, metalness: 0 }), r.x + r.w / 2, 0.03, r.y + r.h / 2);
    chao.castShadow = false;
    grupo.add(chao);

    // Paredes em corte (casa de bonecas), com porta na frente
    const parede = M(tema ? '#46546a' : '#f1f2f0', { roughness: 0.85, metalness: 0 });
    const faixa = M('#' + cor.getHexString(), { roughness: 0.6, metalness: 0 });
    const porta = Math.min(1.1, r.w * 0.3);
    const xPorta = r.x + Math.min(1.0, r.w * 0.15);
    const trechos = [
      [r.x, r.y, r.w, ESPESSURA],                                         // fundo
      [r.x, r.y, ESPESSURA, r.h],                                         // esquerda
      [r.x + r.w - ESPESSURA, r.y, ESPESSURA, r.h],                       // direita
      [r.x, r.y + r.h - ESPESSURA, xPorta - r.x, ESPESSURA],              // frente, antes da porta
      [xPorta + porta, r.y + r.h - ESPESSURA, r.x + r.w - xPorta - porta, ESPESSURA],
    ];
    for (const [x, z, w, d] of trechos) {
      if (w <= 0.05 || d <= 0.05) continue;
      grupo.add(malha(new THREE.BoxGeometry(w, PAREDE, d), parede, x + w / 2, PAREDE / 2, z + d / 2));
      const topo = malha(new THREE.BoxGeometry(w + 0.002, 0.05, d + 0.002), faixa, x + w / 2, PAREDE + 0.02, z + d / 2);
      topo.castShadow = false;
      grupo.add(topo);
    }

    // Moldura de seleção
    const moldura = new THREE.Group();
    const verde = M('#10b981', { roughness: 0.4, metalness: 0, emissive: 0x10b981, emissiveIntensity: 0.35 });
    for (const [x, z, w, d] of [[r.x, r.y - 0.18, r.w, 0.12], [r.x, r.y + r.h + 0.06, r.w, 0.12],
      [r.x - 0.18, r.y - 0.18, 0.12, r.h + 0.36], [r.x + r.w + 0.06, r.y - 0.18, 0.12, r.h + 0.36]]) {
      const m = malha(new THREE.BoxGeometry(w, 0.04, d), verde, x + w / 2, 0.02, z + d / 2);
      m.castShadow = false;
      moldura.add(m);
    }
    moldura.visible = false;
    grupo.add(moldura);
    molduras.set(s.id, moldura);

    clicaveis.push(chao);
    conteudo.add(grupo);
    mobiliar(s, grupo, camadas, tema);

    // Etiqueta HTML com nome, números e gestor
    const div = document.createElement('button');
    div.type = 'button';
    div.className = `map3d-rotulo${s.alerta ? ` alerta-${s.alerta}` : ''}`;
    div.style.setProperty('--cor-sala', corDe(s.id));
    const nome = document.createElement('b');
    nome.append(textoSeguro(s.nome));
    const linha = document.createElement('small');
    const partes = [plural(s.ativos, "{n} ativo", "{n} ativos")];
    if (s.pessoas) partes.push(plural(s.pessoas, "{n} pessoa", "{n} pessoas"));
    if (s.impressoras) partes.push(plural(s.impressoras, "{n} impressora", "{n} impressoras"));
    linha.append(textoSeguro(partes.join(' · ')));
    div.append(nome, linha);
    div.addEventListener('click', () => aoSelecionarSala?.(s.id));
    rotulos.append(div);
    etiquetas.push({ div, pos: new THREE.Vector3(r.x + r.w / 2, PAREDE + 0.25, r.y), sala: s.id });
  }

  function mobiliar(s, grupo, camadas, tema) {
    const r = s.ret;
    const itens = s.itens || [];
    const pontos = s.pontos || [];
    const infra = camadas.rede ? pontos.filter((p) => p.tipo === 'rede') : [];
    const noChao = infra.filter((p) => CHAO.has(p.modelo3d));
    const noTeto = infra.filter((p) => TETO.has(p.modelo3d));
    const impressoras = camadas.impressoras ? pontos.filter((p) => p.tipo === 'impressora') : [];
    const estacoes = camadas.estacoes ? itens.filter((i) => ESTACAO.has(i.tipo)) : [];
    const projetores = camadas.rede ? itens.filter((i) => i.tipo === 'projector') : [];

    // Fundo da sala: infraestrutura de chão e impressoras encostadas na parede.
    const fundo = [...noChao.map((p) => ({ p, tipo: p.modelo3d })), ...impressoras.map((p) => ({ p, tipo: 'printer' }))];
    const largura = r.w - 2 * MARGEM;
    const passo = 1.0;
    const cabem = Math.max(0, Math.floor(largura / passo));
    fundo.slice(0, cabem).forEach(({ p, tipo }, n) => {
      const x = r.x + MARGEM + (n + 0.5) * passo;
      const z = r.y + ESPESSURA + 0.5;
      const g = new THREE.Group();
      g.position.set(x, 0.06, z);
      let alturaBase = 0;
      if (tipo === 'printer') {
        // Multifuncional sobre o gabinete
        g.add(malha(new THREE.BoxGeometry(0.56, 0.36, 0.5), M(tema ? '#4b5563' : '#d8d6d0', { roughness: 0.7, metalness: 0 }), 0, 0.18, 0));
        alturaBase = 0.36;
        const halo = malha(new THREE.CircleGeometry(0.55, 40),
          new THREE.MeshBasicMaterial({ color: SITUACAO[p.situacao] || '#94a3b8', transparent: true, opacity: 0.45, depthWrite: false }), 0, 0.012, 0.05);
        halo.rotation.x = -Math.PI / 2;
        halo.castShadow = false;
        g.add(halo);
        if (p.situacao && p.situacao !== 'ok') animados.push({ objeto: halo, tipo: 'piscar' });
      } else if (SOBRE_MOVEL.has(tipo)) {
        g.add(malha(new THREE.BoxGeometry(0.62, 0.7, 0.5), M(tema ? '#4b5563' : '#cfd5dc', { roughness: 0.6, metalness: 0.2 }), 0, 0.35, 0));
        alturaBase = 0.7;
      }
      const m = modelo(tipo);
      m.position.y = alturaBase;
      g.add(m);
      registrar(g, p.ativo_id, s.id, [p.patrimonio, tServidor(p.rotulo) || (tipo === 'printer' ? t("Impressora") : t("Rede")), p.modelo].filter(Boolean).join(' · '));
      grupo.add(g);
    });

    // Teto: access points, câmeras e projetores
    const teto = [...noTeto.map((p) => ({ id: p.ativo_id, tipo: p.modelo3d, titulo: [p.patrimonio, p.rotulo, p.modelo].filter(Boolean).join(' · ') })),
      ...projetores.map((i) => ({ id: i.id, tipo: 'projector', titulo: [i.patrimonio, ROTULO.projector, i.modelo].filter(Boolean).join(' · ') }))];
    teto.forEach((t, n) => {
      const g = new THREE.Group();
      const fr = (n + 1) / (teto.length + 1);
      g.position.set(r.x + r.w * fr, 2.55, r.y + r.h * (t.tipo === 'camera' ? 0.2 : 0.55));
      g.add(modelo(t.tipo));
      // Haste até o teto imaginário
      g.add(malha(new THREE.CylinderGeometry(0.008, 0.008, 0.35, 6), M('#94a3b8'), 0, 0.17, 0));
      if (t.tipo === 'ap') {
        const anel = malha(new THREE.RingGeometry(0.9, 1.0, 48),
          new THREE.MeshBasicMaterial({ color: '#22d3ee', transparent: true, opacity: 0.35, side: THREE.DoubleSide, depthWrite: false }), 0, -2.47, 0);
        anel.rotation.x = -Math.PI / 2;
        anel.castShadow = false;
        g.add(anel);
        animados.push({ objeto: anel, tipo: 'onda' });
      }
      registrar(g, t.id, s.id, t.titulo);
      grupo.add(g);
    });

    // Estações de trabalho em grade
    if (!estacoes.length) return;
    const topo = r.y + ESPESSURA + (fundo.length ? 1.25 : 0.35);
    const area = { x: r.x + MARGEM, z: topo, w: r.w - 2 * MARGEM, d: r.y + r.h - ESPESSURA - 0.25 - topo };
    let cel = { ...CELULA };
    let cols = Math.max(1, Math.floor(area.w / cel.w));
    let linhas = Math.max(1, Math.floor(area.d / cel.d));
    if (cols * linhas < estacoes.length) {
      cel = { w: 1.5, d: 1.75 };
      cols = Math.max(1, Math.floor(area.w / cel.w));
      linhas = Math.max(1, Math.floor(area.d / cel.d));
    }
    const ordem = [...estacoes].sort((a, b) => (b.id === destaque) - (a.id === destaque));
    const visiveis = ordem.slice(0, cols * linhas);
    const usadas = Math.min(cols, visiveis.length);
    const x0 = area.x + (area.w - usadas * cel.w) / 2;
    const escala = cel.w < CELULA.w ? 0.88 : 1;
    visiveis.forEach((i, n) => {
      const g = new THREE.Group();
      g.position.set(x0 + (n % cols + 0.5) * cel.w, 0.06, area.z + (Math.floor(n / cols) + 0.5) * cel.d);
      g.scale.setScalar(escala);
      const mesa = modelo('desk');
      mesa.position.z = -0.25;
      g.add(mesa);
      const eq = modelo(i.tipo);
      eq.position.set(i.tipo === 'notebook' ? 0 : 0.0, 0.75, i.tipo === 'notebook' ? -0.2 : -0.38);
      g.add(eq);
      const cadeira = modelo('chair');
      cadeira.position.set(0, 0, 0.45);
      cadeira.rotation.y = Math.PI + (n % 3 - 1) * 0.18;
      g.add(cadeira);
      registrar(g, i.id, s.id, [i.patrimonio, i.quem || tServidor(i.tipo_rotulo), [i.marca, i.modelo].filter(Boolean).join(' ')].filter(Boolean).join(' · '));
      grupo.add(g);
    });
    const restantes = estacoes.length - visiveis.length;
    if (restantes > 0) {
      const div = document.createElement('span');
      div.className = 'map3d-mais';
      div.textContent = plural(restantes, "+{n} estação", "+{n} estações");
      rotulos.append(div);
      etiquetas.push({ div, pos: new THREE.Vector3(r.x + r.w - 1.2, 0.4, r.y + r.h - 0.6), sala: s.id });
    }
  }

  function registrar(objeto, id, sala, titulo) {
    if (!id) return;
    objeto.userData.ativo = id;
    objeto.userData.sala = sala;
    objeto.userData.titulo = titulo;
    ativos.set(id, { objeto, sala, titulo });
    clicaveis.push(objeto);
  }

  // --- Seleção e destaque ---------------------------------------------------
  function aplicarSelecao() {
    for (const [id, m] of molduras) m.visible = id === selecionada;
    for (const e of etiquetas) e.div.classList.toggle('selecionada', e.sala === selecionada);
    const alvo = destaque && ativos.get(destaque);
    pino.visible = !!alvo;
    if (alvo) {
      const caixa = new THREE.Box3().setFromObject(alvo.objeto);
      pino.userData.base = caixa.max.y + 0.35;
      pino.position.set((caixa.min.x + caixa.max.x) / 2, pino.userData.base, (caixa.min.z + caixa.max.z) / 2);
    }
  }

  function criarPino() {
    const g = new THREE.Group();
    const cor = new THREE.MeshStandardMaterial({ color: '#10b981', emissive: '#10b981', emissiveIntensity: 0.6, roughness: 0.3 });
    const ponta = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.42, 24), cor);
    ponta.rotation.x = Math.PI;
    ponta.position.y = 0.21;
    const bola = new THREE.Mesh(new THREE.SphereGeometry(0.2, 24, 16), cor);
    bola.position.y = 0.5;
    const anel = new THREE.Mesh(new THREE.RingGeometry(0.35, 0.45, 40),
      new THREE.MeshBasicMaterial({ color: '#10b981', transparent: true, opacity: 0.6, side: THREE.DoubleSide, depthWrite: false }));
    anel.rotation.x = -Math.PI / 2;
    anel.name = 'anel';
    g.add(ponta, bola, anel);
    g.visible = false;
    return g;
  }

  // --- Câmera ---------------------------------------------------------------
  function enquadrarRet(r, { perto = false, alvo = null, imediato = false } = {}) {
    const centro = alvo || new THREE.Vector3(r.x + r.w / 2, 0.6, r.y + r.h / 2);
    const raio = Math.max(Math.hypot(r.w, r.h) / 2, perto ? 2.2 : 4);
    const dist = Math.min(raio / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * (camera.aspect < 1 ? (perto ? 0.85 : 1.0) : perto ? 0.6 : 1.05), 150);
    // Mantém o ângulo horizontal atual; inclinação de ~52° em relação ao chão.
    const atual = camera.position.clone().sub(controles.target);
    const az = atual.lengthSq() > 0.01 ? Math.atan2(atual.x, atual.z) : Math.PI / 4;
    const polar = THREE.MathUtils.degToRad(perto ? 50 : 42);
    const destino = new THREE.Vector3(
      centro.x + dist * Math.sin(polar) * Math.sin(az), centro.y + dist * Math.cos(polar), centro.z + dist * Math.sin(polar) * Math.cos(az));
    voar(destino, centro, imediato);
  }

  function voar(pos, alvo, imediato = false) {
    if (imediato) {
      camera.position.copy(pos);
      controles.target.copy(alvo);
      controles.update();
      voo = null;
      return;
    }
    voo = { p0: camera.position.clone(), a0: controles.target.clone(), p1: pos, a1: alvo, t0: performance.now(), dur: 750 };
  }

  // --- Interação ------------------------------------------------------------
  const raio = new THREE.Raycaster();
  const ponteiro = new THREE.Vector2();
  let toque = null;

  function acertar(e) {
    const caixa = canvas.getBoundingClientRect();
    ponteiro.set(((e.clientX - caixa.left) / caixa.width) * 2 - 1, -((e.clientY - caixa.top) / caixa.height) * 2 + 1);
    raio.setFromCamera(ponteiro, camera);
    const hit = raio.intersectObjects(clicaveis, true)[0];
    let o = hit?.object;
    while (o && o.userData.ativo === undefined && o.userData.sala === undefined) o = o.parent;
    return o || null;
  }

  canvas.addEventListener('pointerdown', (e) => { toque = { x: e.clientX, y: e.clientY }; });
  canvas.addEventListener('pointerup', (e) => {
    if (!toque || Math.hypot(e.clientX - toque.x, e.clientY - toque.y) > 5) { toque = null; return; }
    toque = null;
    const o = acertar(e);
    if (!o) return;
    if (o.userData.ativo) aoSelecionarAtivo?.(o.userData.ativo, o.userData.sala);
    else aoSelecionarSala?.(o.userData.sala);
  });
  canvas.addEventListener('pointermove', (e) => {
    if (e.buttons) { dica.hidden = true; return; }
    const o = acertar(e);
    canvas.style.cursor = o ? 'pointer' : '';
    const titulo = o?.userData.titulo || (o?.userData.sala ? salas.find((s) => s.id === o.userData.sala)?.nome : '');
    dica.hidden = !titulo;
    if (titulo) {
      const caixa = el.getBoundingClientRect();
      dica.textContent = titulo;
      dica.style.transform = `translate(${e.clientX - caixa.left + 14}px, ${e.clientY - caixa.top + 14}px)`;
    }
  });
  canvas.addEventListener('pointerleave', () => { dica.hidden = true; });

  // --- Laço -----------------------------------------------------------------
  const projetado = new THREE.Vector3();
  function quadro(agora) {
    if (!vivo) return;
    raf = requestAnimationFrame(quadro);
    if (!el.isConnected || document.hidden) return;
    if (voo) {
      const t = Math.min(1, (agora - voo.t0) / voo.dur);
      const k = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      camera.position.lerpVectors(voo.p0, voo.p1, k);
      controles.target.lerpVectors(voo.a0, voo.a1, k);
      if (t >= 1) voo = null;
    }
    controles.update();
    const s = agora / 1000;
    if (pino.visible) {
      pino.position.y = pino.userData.base + Math.sin(s * 3) * 0.12;
      const anel = pino.getObjectByName('anel');
      anel.position.y = -pino.position.y + 0.08;
      anel.scale.setScalar(1 + (s % 1.2) * 1.4);
      anel.material.opacity = 0.6 * (1 - (s % 1.2) / 1.2);
    }
    for (const a of animados) {
      if (a.tipo === 'piscar') a.objeto.material.opacity = 0.25 + 0.35 * (0.5 + 0.5 * Math.sin(s * 4));
      else {
        const f = (s * 0.5) % 1;
        a.objeto.scale.setScalar(0.6 + f * 2.6);
        a.objeto.material.opacity = 0.4 * (1 - f);
      }
    }
    renderer.render(cena, camera);
    // Etiquetas acompanham a câmera
    const w = el.clientWidth, h = el.clientHeight;
    for (const e of etiquetas) {
      projetado.copy(e.pos).project(camera);
      const fora = projetado.z > 1 || Math.abs(projetado.x) > 1.2 || Math.abs(projetado.y) > 1.2;
      e.div.style.display = fora ? 'none' : '';
      if (!fora) e.div.style.transform = `translate(${(projetado.x + 1) / 2 * w}px, ${(1 - projetado.y) / 2 * h}px) translate(-50%, -100%)`;
    }
  }
  raf = requestAnimationFrame(quadro);

  return {
    el,
    /** Desenha o andar. `focar`: id da sala para aproximar; `primeiro`: enquadra o andar. */
    mostrar({ salas: lista, selecionada: sel, destaque: dest, camadas, focar, chaveDados }) {
      selecionada = sel;
      destaque = dest;
      const nova = JSON.stringify([chaveDados, camadas, escuro(), lista.map((s) => [s.id, s.ret])]);
      const reconstruiu = nova !== chave;
      if (reconstruiu) {
        chave = nova;
        construir(lista, camadas);
      }
      requestAnimationFrame(() => {
        redimensionar();
        aplicarSelecao();
        const sala = focar && lista.find((s) => s.id === focar);
        if (sala) {
          const alvo = destaque && ativos.get(destaque);
          if (alvo) {
            const c = new THREE.Box3().setFromObject(alvo.objeto).getCenter(new THREE.Vector3());
            enquadrarRet({ x: c.x - 2.5, y: c.z - 2.5, w: 5, h: 5 }, { perto: true, alvo: c });
          } else enquadrarRet(sala.ret, { perto: true });
        } else if (reconstruiu) enquadrarRet(limites, { imediato: true });
      });
    },
    enquadrar() { enquadrarRet(limites); },
    focarSala(id) { const s = salas.find((x) => x.id === id); if (s) enquadrarRet(s.ret, { perto: true }); },
    zoom(f) {
      const off = camera.position.clone().sub(controles.target).multiplyScalar(f);
      const len = THREE.MathUtils.clamp(off.length(), controles.minDistance, controles.maxDistance);
      voar(controles.target.clone().add(off.setLength(len)), controles.target.clone());
    },
    girar() {
      const off = camera.position.clone().sub(controles.target).applyAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 2);
      voar(controles.target.clone().add(off), controles.target.clone());
    },
    destruir() {
      vivo = false;
      cancelAnimationFrame(raf);
      observador.disconnect();
      controles.dispose();
      limpar();
      ambiente.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      el.remove();
    },
  };
}

/**
 * Retângulo de uma sala mostrada sozinha (o "mapa" do departamento): grande o
 * bastante para caber cada estação numa mesa e cada impressora e equipamento de
 * rede encostado na parede do fundo. Não depende das camadas ligadas, para a
 * sala não mudar de tamanho ao ligar ou desligar uma camada.
 */
export function dimensionarSala(sala) {
  const estacoes = (sala.itens || []).filter((i) => ESTACAO.has(i.tipo)).length;
  const fundo = (sala.pontos || []).filter((p) => p.tipo === 'impressora' || (p.tipo === 'rede' && CHAO.has(p.modelo3d))).length;
  const cols = estacoes ? Math.min(Math.max(Math.ceil(Math.sqrt(estacoes * 1.6)), 2), 10) : 0;
  const linhas = cols ? Math.ceil(estacoes / cols) : 0;
  const w = Math.max(2 * MARGEM + cols * CELULA.w + 0.4, 2 * MARGEM + fundo * 1.0 + 0.4, 7);
  const h = Math.max(2 * ESPESSURA + (fundo ? 1.25 : 0.35) + linhas * CELULA.d + 0.25 + 0.5, 5.5);
  return { x: 0, y: 0, w: Math.round(w * 10) / 10, h: Math.round(h * 10) / 10 };
}

function calcularLimites(salas) {
  if (!salas.length) return { x: 0, y: 0, w: 20, h: 14 };
  const x0 = Math.min(...salas.map((s) => s.ret.x)) - 1;
  const y0 = Math.min(...salas.map((s) => s.ret.y)) - 1;
  const x1 = Math.max(...salas.map((s) => s.ret.x + s.ret.w)) + 1;
  const y1 = Math.max(...salas.map((s) => s.ret.y + s.ret.h)) + 1;
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
