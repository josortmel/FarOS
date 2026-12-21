/* ============================================================
   ficha.js — c3 de las tareas que se repiten (#1515, boceto de Lienzo
   aprobado por Pepe el 7-dic). En TODA ficha de una tarea que se repite
   va arriba el selector de dos posiciones:
   · «Solo el jueves 10»            → PATCH /api/fichas/{id}, completar, anular
   · «Del jueves 10 en adelante»    → POST /api/plantillas/{id}/aplicar|terminar
     (la cuenta, del dry_run: la tira de 4 semanas y el resumen)
   La franja (descanso, siesta…) usa el mismo selector, sin «Hecha» ni
   estado: mover o quitar ese día; cambiar la franja o borrarla.
   El cambio empieza en el día de la ficha, no en hoy.
   Sin estado optimista: tras cada cambio, app.js vuelve a pedir el
   calendario y reabre la ficha. El rechazo del motor siempre se ve.
   Idioma: lo fijo con tr() (catálogo locales/en.json); las frases con
   fechas o cifras, ENTERAS por idioma con L(es, en); fechas por Intl.
   ============================================================ */

import { api, ApiError } from '../api.js';
import { esc, humanError } from '../util.js';
import { t as tr, applyI18n, diaLargo, diaLetra, mesCorto } from '../i18n.js';
import { getState } from '../store.js';
import { toast, toastReject } from './toast.js';
import { evidenceDialog } from './modal.js';
import { openModal } from './shell.js';
import { todayISO } from './calendar.js';
import { toMin, toHHMM, diaNombre, diaMes, fechaHora, ICON_REP, franjaIcon, L } from './calendar_day.js';

/* nombre del día de la máscara L-D (índice 0 = lunes) en el idioma activo */
const diaDeMascara = (i) => diaLargo((i + 1) % 7);
/* «a, b y c» / «a, b and c» */
const enLista = (xs) => (xs.length > 1 ? `${xs.slice(0, -1).join(', ')} ${L('y', 'and')} ${xs.at(-1)}` : (xs[0] ?? ''));
const dias = (n) => L(n === 1 ? '1 día' : `${n} días`, n === 1 ? '1 day' : `${n} days`);

/* ---------- fechas ---------- */
function isoOf(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
export function addDays(iso, n) {
  const d = new Date(iso + 'T00:00:00');
  d.setDate(d.getDate() + n);
  return isoOf(d);
}
export function mondayOf(iso) {
  const d = new Date(iso + 'T00:00:00');
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return isoOf(d);
}
/* «viernes 11» si es del mismo mes que la ficha; si no, «1 de enero» (así lo dice el boceto) */
function diaRango(iso, ref) {
  return iso.slice(0, 7) === ref.slice(0, 7) ? diaNombre(iso) : diaMes(iso);
}
/* «del viernes 11 al 1 de enero» / «from Friday 11 to January 1» (o «el viernes 11» si es uno) */
function rangoTexto(a, b, ref) {
  if (a === b) return L(`el ${diaRango(a, ref)}`, `on ${diaRango(a, ref)}`);
  return L(`del ${diaRango(a, ref)} al ${diaRango(b, ref)}`, `from ${diaRango(a, ref)} to ${diaRango(b, ref)}`);
}
const endOf = (hora, dur) => (hora ? toHHMM(Math.min(toMin(hora) + Number(dur || 60), 24 * 60 - 1)) : '');
const durOf = (a, b) => {
  const d = toMin(b) - toMin(a);
  return d > 0 ? d : null;
};

/* «cada día laborable», «cada día», «los lunes, miércoles y viernes»… desde la máscara L-D o la cadencia */
function repiteTexto(t) {
  const m = t.dias_semana;
  if (m && m.length === 7) {
    if (m === '1111111') return tr('cada día');
    if (m === '1111100') return tr('cada día laborable');
    const ds = [...m].map((c, i) => (c === '1' ? diaDeMascara(i) : null)).filter(Boolean);
    return ds.length === 1 ? L(`cada ${ds[0]}`, `every ${ds[0]}`) : L(`los ${enLista(ds)}`, `on ${enLista(ds)}`);
  }
  const n = Number(t.cadence_days);
  if (n === 1) return tr('cada día');
  if (n === 7) return tr('cada semana');
  return L(`cada ${n} días`, `every ${n} days`);
}

/* ---------- carga: la ficha y sus cuatro semanas, en UNA petición ---------- */
async function cargar(t, ref) {
  const hoy = todayISO();
  const day = ref?.date ?? hoy;
  const from = mondayOf(day);
  const to = addDays(from, 27);
  let rows = (await api().fichas(from, to)).filter((f) => f.template_id === t.id);
  let f = ref?.instance_id ? rows.find((r) => r.id === ref.instance_id) : null;
  if (!f && !ref?.instance_id) {
    /* abierta desde el kanban (sin día): la próxima pendiente de hoy en adelante */
    f =
      rows.find((r) => r.estado === 'pendiente' && r.fecha >= hoy) ??
      rows.find((r) => r.fecha >= hoy) ??
      rows[rows.length - 1] ??
      null;
    if (f && mondayOf(f.fecha) !== from) {
      const from2 = mondayOf(f.fecha);
      rows = (await api().fichas(from2, addDays(from2, 27))).filter((r) => r.template_id === t.id);
      return { f, rows, from: from2 };
    }
  }
  return { f, rows, from };
}

/* ---------- lo que el día tiene propio (se marca in--edited) ---------- */
function propios(t, f) {
  return {
    titulo: (f.titulo ?? '') !== (t.title ?? ''),
    descripcion: (f.descripcion ?? '') !== (t.description ?? ''),
    hora: Boolean(f.hora_plantilla) && f.hora !== f.hora_plantilla,
    fecha: f.fecha !== f.fecha_plantilla,
    duracion: f.duracion_min != null && t.duration_min != null && Number(f.duracion_min) !== Number(t.duration_min),
    owner: (f.owner ?? '') !== (t.owner ?? ''),
  };
}

/* «Este día tiene su propia hora (le tocaba a las 17:15) y su propio texto.» */
function notaPropia(t, f, p) {
  const partes = [];
  if (p.hora)
    partes.push(
      L(`su propia hora (le tocaba a las ${f.hora_plantilla})`, `its own time (it was due at ${f.hora_plantilla})`),
    );
  else if (p.duracion)
    partes.push(L(`su propia duración (eran ${t.duration_min} min)`, `its own length (it was ${t.duration_min} min)`));
  if (p.titulo || p.descripcion) partes.push(L('su propio texto', 'its own text'));
  if (p.owner)
    partes.push(L(`su propio dueño (era de ${t.owner ?? '—'})`, `its own owner (it was ${t.owner ?? '—'}'s)`));
  /* Lienzo (10-dic): el día movido lo dice primero, en corto: «Este día se ha movido del jue 10 al vie 11» */
  if (p.fecha) {
    const de = diaNombre(f.fecha_plantilla, true);
    const a = diaNombre(f.fecha, true);
    if (!partes.length) return L(`Este día se ha movido del ${de} al ${a}.`, `This day was moved from ${de} to ${a}.`);
    return L(
      `Este día se ha movido del ${de} al ${a} y tiene ${enLista(partes)}.`,
      `This day was moved from ${de} to ${a} and has ${enLista(partes)}.`,
    );
  }
  if (!partes.length) return '';
  return L(`Este día tiene ${enLista(partes)}.`, `This day has ${enLista(partes)}.`);
}

/* ============================================================
   La sección: selector + posición. ctx = { ref, pos, prefill, onChanged(next) }
   onChanged({ pos, close, res }) → app.js vuelve a pedir y reabre (o cierra).
   ============================================================ */
export function renderRepite(t, ctx = {}) {
  const sec = document.createElement('section');
  sec.className = 'panel__section ficha-rep';
  sec.setAttribute('aria-busy', 'true');
  /* skeleton con la forma final: selector y cuatro campos */
  sec.innerHTML = `
    <div class="seg seg--skel" aria-hidden="true"><span></span><span></span></div>
    <div class="ff ff--skel" aria-hidden="true"><span></span></div>
    <div class="ff ff--skel" aria-hidden="true"><span></span></div>
    <div class="ff ff--skel" aria-hidden="true"><span></span></div>`;
  cargar(t, ctx.ref)
    .then(({ f, rows, from }) => {
      sec.removeAttribute('aria-busy');
      if (!f) {
        sec.innerHTML = `<p class="ficha-rep__empty">${esc(tr('Esta tarea no tiene días en las próximas cuatro semanas: la serie ha terminado o todavía no empieza.'))}</p>`;
        return;
      }
      pintar(sec, t, f, rows, from, ctx);
    })
    .catch((err) => {
      sec.removeAttribute('aria-busy');
      sec.innerHTML = `<p class="ficha-rep__empty">${esc(tr('No se pudieron leer los días de esta tarea:'))} ${esc(humanError(err))}</p>`;
    });
  return sec;
}

function pintar(sec, t, f, rows, from, ctx) {
  const franja = t.tipo === 'franja';
  const dia = diaNombre(f.fecha);
  const diaC = diaNombre(f.fecha, true);
  let pos = ctx.pos === 'serie' ? 'serie' : 'dia';
  sec.innerHTML = '';
  sec.classList.toggle('ficha-rep--franja', franja);

  const seg = document.createElement('div');
  seg.className = 'seg';
  seg.setAttribute('role', 'radiogroup');
  seg.setAttribute('aria-label', tr('Qué cambias'));
  seg.innerHTML = `
    <button type="button" role="radio" data-pos="dia"><span class="seg__long">${esc(L(`Solo el ${dia}`, `Only ${dia}`))}</span><span class="seg__short">${esc(L(`Solo el ${diaC}`, `Only ${diaC}`))}</span></button>
    <button type="button" role="radio" data-pos="serie"><span class="seg__long">${esc(L(`Del ${dia} en adelante`, `From ${dia} on`))}</span><span class="seg__short">${esc(L(`Del ${diaC} en adelante`, `From ${diaC} on`))}</span></button>`;
  sec.appendChild(seg);
  const body = document.createElement('div');
  body.className = 'ficha-rep__body';
  sec.appendChild(body);

  const paint = () => {
    seg.querySelectorAll('button').forEach((b) => {
      const on = b.dataset.pos === pos;
      b.classList.toggle('on', on);
      b.classList.toggle('on--all', on && pos === 'serie');
      b.setAttribute('aria-checked', String(on));
      b.tabIndex = on ? 0 : -1;
    });
    /* la hoja del móvil crece a pantalla completa en «de aquí en adelante» */
    document.getElementById('panel')?.classList.toggle('is-serie', pos === 'serie');
    body.innerHTML = '';
    if (franja) body.appendChild(pos === 'dia' ? franjaDia(t, f, ctx) : franjaSerie(t, f, ctx));
    else body.appendChild(pos === 'dia' ? tareaDia(t, f, ctx) : tareaSerie(t, f, rows, from, ctx));
    applyI18n(body);
  };
  const go = (p) => {
    if (p === pos) return;
    pos = p;
    paint();
  };
  seg.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => go(b.dataset.pos)));
  /* radiogroup: las flechas cambian de posición (patrón WAI-ARIA) */
  seg.addEventListener('keydown', (e) => {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
    e.preventDefault();
    go(pos === 'dia' ? 'serie' : 'dia');
    seg.querySelector(`[data-pos="${pos}"]`).focus();
  });
  paint();
}

/* ---------- llamadas al motor: el rechazo SIEMPRE se enseña ---------- */
function rechazo(err) {
  if (err instanceof ApiError && [400, 403, 404, 409].includes(err.status)) toastReject(humanError(err));
  else toast(`${tr('No se pudo guardar:')} ${humanError(err)}`, 'reject');
}
async function llamar(fn, okText, ctx, next) {
  try {
    const res = await fn();
    if (okText) toast(typeof okText === 'function' ? okText(res) : okText, 'ok');
    ctx.onChanged?.({ ...(next ?? {}), res });
    return res;
  } catch (err) {
    rechazo(err);
    return null;
  }
}
const agent = () => getState().agent;
const agentes = (t, f) => [...new Set([...(getState().meta?.agents ?? []), t.owner, f.owner].filter(Boolean))];
const ownerOptions = (list, cur) =>
  list.map((a) => `<option value="${esc(a)}"${a === cur ? ' selected' : ''}>${esc(a)}</option>`).join('') +
  (cur ? '' : `<option value="" selected>${esc(tr('de quién la coja'))}</option>`);
const errHora = () => tr('La hora de fin tiene que ser después de la de inicio.');

function busy(btns, on) {
  btns.forEach((b) => {
    if (b) b.disabled = on;
  });
}

/* #1547 (Pepe, 10-dic): la tarea que se repite y se completa sola al acabar su hora. «Hecha sola» = la marcó
   FarOS (hecha_por «faros») en una que se completa sola; una marcada a mano antes de su hora es «hecha» de siempre */
const autoDe = (t, f) => Boolean(f.autocompleta ?? t.autocompleta);
const esSola = (t, f) => f.estado === 'hecha' && f.hecha_por === 'faros' && autoDe(t, f);
/* «Se marcará hecha sola a las 12:30»: su hora más su duración, la de ESE día; sin hora, al acabar el día */
function lineaAuto(f) {
  if (!f.hora) return tr('Se marcará hecha sola al acabar el día');
  /* como instancias.autocompletar: sin duración, al llegar su hora (no la hora por defecto de 60 min de endOf) */
  const fin = toHHMM(Math.min(toMin(f.hora) + Number(f.duracion_min || 0), 24 * 60 - 1));
  return L(`Se marcará hecha sola a las ${fin}`, `It will be marked done by itself at ${fin}`);
}
/* «Se marcó sola a las 12:30, al acabar su hora» (hecha_at es la hora en que acabó su rato) */
function bannerSola(f) {
  if (!f.hora || !f.hecha_at) return tr('Se marcó sola al acabar el día');
  const h = f.hecha_at.slice(11, 16);
  return L(`Se marcó sola a las ${h}, al acabar su hora`, `Marked done by itself at ${h}, when its time was over`);
}

const ICON_MOVE =
  '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 21h14"/></svg>';

/* ============================================================
   Tarea · «solo este día»
   Un día hecho es historial: sus campos se leen, no se editan, y no hay
   nota que ofrezca cambiarlo. Un día no cumplido sí se edita y se puede
   marcar como hecho (eso es «hecha tarde»).
   ============================================================ */
function tareaDia(t, f, ctx) {
  const p = propios(t, f);
  const dia = diaNombre(f.fecha);
  const hecha = f.estado === 'hecha';
  const wrap = document.createElement('div');
  const fin = endOf(f.hora, f.duracion_min);
  const tarde = hecha && f.hecha_at && f.hecha_at.slice(0, 10) > f.fecha;
  const sola = esSola(t, f);
  const estado = sola
    ? `<p class="ficha-rep__estado is-sola">${esc(bannerSola(f))}</p>`
    : hecha
      ? `<p class="ficha-rep__estado ${tarde ? 'is-tarde' : 'is-hecha'}">${esc(
          tarde
            ? L(`Hecha tarde: ${fechaHora(f.hecha_at, f.fecha)}`, `Done late: ${fechaHora(f.hecha_at, f.fecha)}`)
            : f.hecha_at
              ? L(`Hecha ${fechaHora(f.hecha_at, f.fecha)}`, `Done ${fechaHora(f.hecha_at, f.fecha)}`)
              : tr('Hecha'),
        )}${f.hecha_por ? ` · ${esc(f.hecha_por)}` : ''}</p>`
      : f.estado === 'no_cumplida'
        ? `<p class="ficha-rep__estado is-miss">${esc(tr('No cumplida: el día pasó sin hacerla. Se queda en su día; si la hiciste, márcala como hecha.'))}</p>`
        : '';
  if (hecha && !sola) {
    /* solo lectura: texto, no campos. Una hecha SOLA no es historial: se edita como una pendiente (#1559) */
    wrap.innerHTML = `
      ${estado}
      <dl class="fields">
        <dt>${esc(tr('Título'))}</dt><dd>${esc(f.titulo ?? '')}</dd>
        <dt>${esc(tr('Qué hacer'))}</dt><dd class="fields__txt">${esc(f.descripcion ?? '—')}</dd>
        <dt>${esc(tr('Hora'))}</dt><dd class="fields__mono">${esc(f.hora ?? '—')}${fin ? `–${esc(fin)}` : ''}</dd>
        <dt>${esc(tr('Dueño'))}</dt><dd>${esc(f.owner ?? '—')}</dd>
        ${f.evidencia ? `<dt>${esc(tr('Evidencia'))}</dt><dd class="fields__txt">${esc(f.evidencia)}</dd>` : ''}
      </dl>
      <p class="scope">${esc(tr('Un día hecho se queda como está: es historial.'))}</p>`;
    return wrap;
  }
  const nota = notaPropia(t, f, p);
  wrap.innerHTML = `
    ${estado}
    <form class="ficha-rep__form" novalidate>
      <div class="ff"><label for="fd-tit">${esc(tr('Título'))}</label><input id="fd-tit" class="in${p.titulo ? ' in--edited' : ''}" value="${esc(f.titulo ?? '')}" required></div>
      <div class="ff ff--top"><label for="fd-desc">${esc(tr('Qué hacer'))}</label><textarea id="fd-desc" rows="3" class="in in--area${p.descripcion ? ' in--edited' : ''}">${esc(f.descripcion ?? '')}</textarea></div>
      <div class="ff"><label for="fd-fecha">${esc(tr('Día'))}</label><input id="fd-fecha" type="date" class="in in--date${p.fecha ? ' in--edited' : ''}" value="${esc(f.fecha)}" required></div>
      <div class="ff"><label for="fd-de">${esc(tr('Hora'))}</label><div class="row"><input id="fd-de" type="time" class="in in--time${p.hora ? ' in--edited' : ''}" value="${esc(f.hora ?? '')}" aria-label="${esc(tr('Hora de inicio'))}"><span class="dash">–</span><input id="fd-a" type="time" class="in in--time${p.duracion ? ' in--edited' : ''}" value="${esc(fin)}" aria-label="${esc(tr('Hora de fin'))}"></div></div>
      ${autoDe(t, f) && f.estado === 'pendiente' ? `<p class="ficha-rep__auto">${esc(lineaAuto(f))}</p>` : ''}
      <div class="ff"><label for="fd-own">${esc(tr('Dueño'))}</label><select id="fd-own" class="in in--sel${p.owner ? ' in--edited' : ''}">${ownerOptions(agentes(t, f), f.owner)}</select></div>
      ${nota ? `<p class="ficha__note">${ICON_MOVE}<span>${esc(nota)} <button type="button" class="link" data-volver>${esc(tr('Volver a lo de la plantilla'))}</button></span></p>` : ''}
      <p class="ficha-rep__err" role="alert" hidden></p>
      <div class="acts">
        ${
          sola
            ? `<button type="button" class="btn btn--ghost" data-desmarcar>${esc(tr('No la hice'))}</button>`
            : `<button type="button" class="btn btn--ok" data-hecha>${esc(tr('Hecha'))}</button>`
        }
        <button type="submit" class="btn btn--ghost">${esc(tr('Guardar este día'))}</button>
        ${sola ? '' : `<button type="button" class="btn btn--danger" data-quitar>${esc(tr('Quitar este día'))}</button>`}
      </div>
      <p class="scope">${esc(L(`Los demás días no se tocan. Para cambiarlos todos, pasa arriba a «Del ${dia} en adelante».`, `The other days are not touched. To change them all, switch above to “From ${dia} on”.`))}</p>
    </form>`;
  const q = (s) => wrap.querySelector(s);
  const err = q('.ficha-rep__err');
  const btns = [...wrap.querySelectorAll('.acts .btn')];
  const fail = (msg, campo) => {
    err.hidden = false;
    err.textContent = msg;
    campo?.focus();
  };
  q('form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const tit = q('#fd-tit').value.trim();
    if (!tit) return fail(tr('El título no puede quedar vacío.'), q('#fd-tit'));
    const de = q('#fd-de').value,
      a = q('#fd-a').value;
    const dur = de && a ? durOf(de, a) : null;
    if (de && a && !dur) return fail(errHora(), q('#fd-a'));
    err.hidden = true;
    const fe = q('#fd-fecha').value;
    if (!fe) return fail(tr('El día no puede quedar vacío.'), q('#fd-fecha'));
    const body = { agent: agent() };
    if (fe !== f.fecha) body.fecha = fe;
    if (tit !== (f.titulo ?? '')) body.titulo = tit;
    const desc = q('#fd-desc').value.trim();
    if (desc !== (f.descripcion ?? '')) body.descripcion = desc;
    if (de && de !== f.hora) body.hora = de;
    if (dur && dur !== Number(f.duracion_min)) body.duracion_min = dur;
    const own = q('#fd-own').value;
    if (own && own !== f.owner) body.owner = own;
    if (Object.keys(body).length === 1) {
      toast(tr('No has cambiado nada de este día.'), 'info');
      return;
    }
    busy(btns, true);
    await llamar(
      () => api().patchFicha(f.id, body),
      body.fecha
        ? L(
            `Movido solo el ${dia}: ahora es el ${diaRango(body.fecha, f.fecha)}. Los demás días no se tocan.`,
            `Moved for ${dia} only: it is now on ${diaRango(body.fecha, f.fecha)}. The other days are not touched.`,
          )
        : L(
            `Guardado solo el ${dia}. Los demás días no se tocan.`,
            `Saved for ${dia} only. The other days are not touched.`,
          ),
      ctx,
    );
    busy(btns, false);
  });
  /* #1559: «No la hice» desmarca una hecha sola: vuelve a pendiente, o a no cumplida si su hora ya pasó */
  q('[data-desmarcar]')?.addEventListener('click', async () => {
    busy(btns, true);
    await llamar(
      () => api().desmarcarFicha(f.id, { agent: agent() }),
      L(`«${f.titulo}», desmarcada el ${dia}.`, `“${f.titulo}” unmarked for ${dia}.`),
      ctx,
    );
    busy(btns, false);
  });
  q('[data-hecha]')?.addEventListener('click', async () => {
    const meta = getState().meta ?? {};
    const ev = await evidenceDialog(meta, {
      id: `ficha-${f.id}`,
      title: `${f.titulo} · ${dia}`,
      verify_criteria: f.criterio,
    });
    if (!ev) return;
    const evidencia = `${ev.evidence_type}: ${ev.evidence}${ev.note ? ` — ${ev.note}` : ''}`;
    busy(btns, true);
    await llamar(
      () => api().completarFicha(f.id, { agent: agent(), evidencia }),
      L(`«${f.titulo}», hecha el ${dia}.`, `“${f.titulo}” done for ${dia}.`),
      ctx,
    );
    busy(btns, false);
  });
  /* una hecha sola no se quita (el motor no anula una hecha): primero «No la hice» */
  q('[data-quitar]')?.addEventListener('click', async () => {
    busy(btns, true);
    await llamar(
      () => api().anularFicha(f.id, { agent: agent() }),
      L(`Quitado el ${dia}. Los demás días no se tocan.`, `${dia} removed. The other days are not touched.`),
      ctx,
      { close: true },
    );
    busy(btns, false);
  });
  q('[data-volver]')?.addEventListener('click', async () => {
    const body = { agent: agent() };
    if (p.fecha) body.fecha = f.fecha_plantilla;
    if (p.hora) body.hora = f.hora_plantilla;
    if (p.duracion) body.duracion_min = t.duration_min;
    if (p.titulo) body.titulo = t.title;
    if (p.descripcion) body.descripcion = t.description ?? '';
    if (p.owner && t.owner) body.owner = t.owner;
    busy(btns, true);
    await llamar(
      () => api().patchFicha(f.id, body),
      L(`El ${dia} vuelve a lo de la plantilla.`, `${dia} is back to the template.`),
      ctx,
    );
    busy(btns, false);
  });
  return wrap;
}

/* ============================================================
   La tira de las próximas 4 semanas, del dry_run
   ============================================================ */
function tira(t, rows, from, desde, cuenta) {
  const hoy = todayISO();
  const cambian = new Set((cuenta?.cambian ?? []).map((c) => c.id));
  const quedan = new Map((cuenta?.se_quedan ?? []).map((c) => [c.id, c.motivo]));
  const finde = rows.some((r) => [0, 6].includes(new Date(r.fecha + 'T00:00:00').getDay()));
  const cols = finde ? 7 : 5;
  const byDate = new Map(rows.map((r) => [r.fecha, r]));
  let html = '';
  let nCambia = 0;
  for (let w = 0; w < 4; w++) {
    const lunes = addDays(from, w * 7);
    const d0 = new Date(lunes + 'T00:00:00');
    const lbl = L(`${d0.getDate()} ${mesCorto(d0.getMonth())}`, `${mesCorto(d0.getMonth())} ${d0.getDate()}`);
    html += `<div class="wk" style="--cols:${cols}"><span class="wk__lbl">${esc(lbl)}</span>`;
    for (let i = 0; i < cols; i++) {
      const iso = addDays(lunes, i);
      const r = byDate.get(iso);
      let cls = 'd';
      let que = '';
      if (!r) {
        cls += ' d--none';
        que = tr('no le toca');
      } else if (r.estado === 'hecha') {
        cls += ' d--done';
        que = tr('hecha');
      } else if (r.estado === 'no_cumplida') {
        cls += ' d--miss';
        que = tr('no cumplida');
      } else if (iso >= desde && cambian.has(r.id)) {
        cls += ' d--change';
        que = tr('cambiará');
        nCambia++;
      } else if (r.tocada || quedan.get(r.id) === 'tocada') {
        cls += ' d--moved';
        que = tr('movida a mano');
      }
      if (iso === hoy) cls += ' d--today';
      html += `<i class="${cls}" title="${esc(diaNombre(iso))}${que ? ' · ' + esc(que) : ''}"></i>`;
    }
    html += '</div>';
  }
  const label = L(
    `Las próximas cuatro semanas, desde el ${diaMes(from)}: ${dias(nCambia)} cambiarán`,
    `The next four weeks, from ${diaMes(from)}: ${dias(nCambia)} will change`,
  );
  return `<div class="strip" role="img" aria-label="${esc(label)}">${html}</div>
    <div class="strip-key">
      <span><i class="d d--done"></i>${esc(tr('hecha'))}</span><span><i class="d d--miss"></i>${esc(tr('no cumplida'))}</span>
      <span><i class="d d--moved"></i>${esc(tr('movida a mano'))}</span><span><i class="d d--change"></i>${esc(tr('cambiará'))}</span>
    </div>`;
}

/* «Si guardas, 16 días pasan a las 17:00 y con el texto nuevo, del viernes 11 al 1 de enero.
    Se quedan como están: el jueves 10, que tiene su propia hora, y los días anteriores al jueves 10.» */
function resumen(cuenta, cambios, desde, rows) {
  const n = cuenta.cambian.length;
  if (!n)
    return esc(
      L(
        `Si guardas, no cambia ningún día del ${diaNombre(desde)} en adelante: todos tienen algo propio o ya pasaron.`,
        `If you save, no day from ${diaNombre(desde)} on changes: they all have something of their own or are past.`,
      ),
    );
  const partes = [];
  if ('preferred_time' in cambios)
    partes.push(L(`pasan a las ${cambios.preferred_time}`, `move to ${cambios.preferred_time}`));
  if ('duration_min' in cambios)
    partes.push(L(`duran ${cambios.duration_min} min`, `last ${cambios.duration_min} min`));
  if ('owner' in cambios) partes.push(L(`pasan a ${cambios.owner}`, `go to ${cambios.owner}`));
  if ('title' in cambios || 'description' in cambios) partes.push(L('con el texto nuevo', 'with the new text'));
  const que = partes.length ? enLista(partes) : L('cambian', 'change');
  const rango = rangoTexto(cuenta.cambian[0].fecha, cuenta.cambian.at(-1).fecha, desde);
  const quedan = [];
  const tocadas = cuenta.se_quedan.filter((s) => s.motivo === 'tocada');
  if (tocadas.length === 1) {
    const r = rows.find((x) => x.id === tocadas[0].id);
    const d = diaNombre(tocadas[0].fecha);
    quedan.push(
      r && r.hora !== r.hora_plantilla
        ? L(`el ${d}, que tiene su propia hora`, `${d}, which has its own time`)
        : L(`el ${d}, que tiene cambios propios`, `${d}, which has its own changes`),
    );
  } else if (tocadas.length > 1)
    quedan.push(L(`${tocadas.length} días cambiados a mano`, `${tocadas.length} days changed by hand`));
  const hechas = cuenta.se_quedan.filter((s) => s.motivo === 'hecha').length;
  if (hechas)
    quedan.push(
      L(
        hechas === 1 ? 'el que ya está hecho' : `${hechas} ya hechos`,
        hechas === 1 ? 'the one already done' : `${hechas} already done`,
      ),
    );
  const nc = cuenta.se_quedan.filter((s) => s.motivo === 'no_cumplida').length;
  if (nc)
    quedan.push(L(nc === 1 ? 'el no cumplido' : `${nc} no cumplidos`, nc === 1 ? 'the missed one' : `${nc} missed`));
  quedan.push(L(`los días anteriores al ${diaNombre(desde)}`, `the days before ${diaNombre(desde)}`));
  return L(
    `Si guardas, <b>${esc(dias(n))}</b> ${esc(que)}, ${esc(rango)}. <b>Se quedan como están</b>: ${esc(enLista(quedan))}.`,
    `If you save, <b>${esc(dias(n))}</b> ${esc(que)}, ${esc(rango)}. <b>Left as they are</b>: ${esc(enLista(quedan))}.`,
  );
}

/* ---------- «Convertirla en franja» / «Convertirla en tarea» (PATCH tipo; Lienzo, 10-dic) ---------- */
function convertir(slot, t, ctx) {
  const aFranja = t.tipo !== 'franja';
  const prev = slot.innerHTML;
  slot.innerHTML = `
    <p class="confirm confirm--neutral">${esc(
      aFranja
        ? tr(
            'Sus días dejan de tener estado y pasan al fondo de la columna: tiempo protegido, que no se cumple ni se incumple. Los días ya hechos o no cumplidos se quedan como historial.',
          )
        : tr(
            'Sus días vuelven a ser tareas con estado: se marcan como hechas y, si pasa el día sin hacerlas, quedan no cumplidas.',
          ),
    )}</p>
    <div class="acts"><button type="button" class="btn btn--main" data-yes>${esc(tr(aFranja ? 'Convertir en franja' : 'Convertir en tarea'))}</button><button type="button" class="btn btn--ghost" data-no>${esc(tr('Cancelar'))}</button></div>`;
  slot.querySelector('[data-yes]').focus();
  slot.querySelector('[data-no]').addEventListener('click', () => {
    slot.innerHTML = prev;
    ctx.onChanged?.({ pos: 'serie', soloRepintar: true });
  });
  slot.querySelector('[data-yes]').addEventListener('click', async (e) => {
    e.currentTarget.disabled = true;
    await llamar(
      () => api().patchTicket(t.id, { agent: agent(), tipo: aFranja ? 'franja' : 'tarea' }),
      aFranja
        ? L(`«${t.title}» es ahora una franja.`, `“${t.title}” is now a protected slot.`)
        : L(`«${t.title}» vuelve a ser una tarea.`, `“${t.title}” is a task again.`),
      ctx,
      { pos: 'dia' },
    );
  });
}

/* ============================================================
   Tarea · «del jueves 10 en adelante»
   ============================================================ */
function tareaSerie(t, f, rows, from, ctx) {
  const dia = diaNombre(f.fecha);
  const desde = f.fecha;
  const pre = ctx.prefill ?? {};
  const wrap = document.createElement('div');
  const hora0 = t.preferred_time ?? '';
  const hora = pre.preferred_time ?? hora0;
  const dur = pre.duration_min ?? t.duration_min ?? 60;
  const own = pre.owner ?? t.owner ?? '';
  const mask = t.dias_semana && t.dias_semana.length === 7 ? t.dias_semana : null;
  const auto0 = Boolean(t.autocompleta);
  const repOpts = [
    ['1111100', tr('cada día laborable')],
    ['1111111', tr('cada día')],
  ];
  if (mask && !repOpts.some(([m]) => m === mask)) repOpts.unshift([mask, repiteTexto(t)]);
  wrap.innerHTML = `
    <form class="ficha-rep__form" novalidate>
      <div class="ff"><label for="fs-tit">${esc(tr('Título'))}</label><input id="fs-tit" class="in" value="${esc(t.title ?? '')}" required></div>
      <div class="ff ff--top"><label for="fs-desc">${esc(tr('Qué hacer'))}</label><textarea id="fs-desc" rows="3" class="in in--area">${esc(t.description ?? '')}</textarea></div>
      <div class="ff"><label for="fs-rep">${esc(tr('Se repite'))}</label>${
        mask || Number(t.cadence_days) === 1
          ? `<select id="fs-rep" class="in in--sel">${repOpts
              .map(([m, l]) => `<option value="${m}"${m === (mask ?? '1111111') ? ' selected' : ''}>${esc(l)}</option>`)
              .join('')}</select>`
          : `<span class="in in--static">${esc(repiteTexto(t))}</span>`
      }</div>
      <div class="ff"><label for="fs-de">${esc(tr('Hora'))}</label><div class="hora"><span class="in-was" data-was hidden><span class="in-was__pre">${esc(L('antes', 'before'))} </span><s class="was">${esc(hora0)}</s></span><div class="row"><input id="fs-de" type="time" class="in in--time" value="${esc(hora)}" aria-label="${esc(tr('Hora de inicio'))}"><span class="dash">–</span><input id="fs-a" type="time" class="in in--time" value="${esc(endOf(hora, dur))}" aria-label="${esc(tr('Hora de fin'))}"></div></div></div>
      <div class="ff"><label for="fs-own">${esc(tr('Dueño'))}</label><select id="fs-own" class="in in--sel">${ownerOptions(agentes(t, f), own)}</select></div>
      <div class="ff"><span class="ff__label" id="fs-auto-lbl">${esc(tr('Se cumple'))}</span><label class="tog-row"><input type="checkbox" id="fs-auto" class="tog" role="switch" aria-labelledby="fs-auto-lbl fs-auto-txt"${auto0 ? ' checked' : ''}><span class="tog-txt" id="fs-auto-txt">${esc(tr('Sola, al acabar su hora'))}</span></label></div>
      <p class="strip-label">${esc(tr('Las próximas cuatro semanas'))}</p>
      <div class="strip-wrap" aria-busy="true"><div class="strip strip--skel" aria-hidden="true"></div></div>
      <p class="preview" aria-live="polite">${esc(tr('Contando los días…'))}</p>
      <p class="ficha-rep__err" role="alert" hidden></p>
      <div class="acts">
        <button type="submit" class="btn btn--main" disabled>${esc(L(`Guardar del ${dia} en adelante`, `Save from ${dia} on`))}</button>
        <button type="button" class="btn btn--ghost" data-cancel>${esc(tr('Cancelar'))}</button>
      </div>
      <div class="ficha-rep__stop">
        <p class="scope"><button type="button" class="link link--danger" data-stop>${esc(L(`Dejar de repetirla del ${dia} en adelante`, `Stop repeating it from ${dia} on`))}</button>: ${esc(tr('los días pasados se quedan como historial.'))}</p>
      </div>
      <div class="ficha-rep__conv">
        <p class="scope"><button type="button" class="link link--quiet" data-conv>${esc(tr('Convertirla en franja (tiempo protegido, sin estado)'))}</button></p>
      </div>
    </form>`;
  const q = (s) => wrap.querySelector(s);
  const err = q('.ficha-rep__err');
  const save = q('button[type=submit]');
  let cuenta = null;
  /* el interruptor no va por aplicar: es de la tarea entera, con un PATCH aparte (autocompleta 0|1) */
  const autoCambia = () => q('#fs-auto').checked !== auto0;
  const fraseAuto = () =>
    autoCambia()
      ? ` ${esc(q('#fs-auto').checked ? tr('Desde ahora se marcará hecha sola al acabar su hora.') : tr('Desde ahora habrá que marcarla hecha a mano.'))}`
      : '';

  const cambios = () => {
    const c = {};
    const tit = q('#fs-tit').value.trim();
    if (tit && tit !== t.title) c.title = tit;
    const desc = q('#fs-desc').value.trim();
    if (desc !== (t.description ?? '')) c.description = desc;
    const de = q('#fs-de').value,
      a = q('#fs-a').value;
    if (de && de !== hora0) c.preferred_time = de;
    const d = de && a ? durOf(de, a) : null;
    if (d && d !== Number(t.duration_min)) c.duration_min = d;
    const o = q('#fs-own').value;
    if (o && o !== t.owner) c.owner = o;
    return c;
  };
  const refresh = () => {
    const c = cambios();
    const de = q('#fs-de').value;
    q('[data-was]').hidden = !(de && hora0 && de !== hora0);
    q('#fs-de').classList.toggle('in--edited', Boolean(de && de !== hora0));
    q('#fs-tit').classList.toggle('in--edited', 'title' in c);
    q('#fs-desc').classList.toggle('in--edited', 'description' in c);
    q('#fs-own').classList.toggle('in--edited', 'owner' in c);
    q('#fs-a').classList.toggle('in--edited', 'duration_min' in c);
    const rep = q('#fs-rep');
    rep?.classList.toggle('in--edited', rep.value !== (mask ?? '1111111'));
    if (cuenta) q('.preview').innerHTML = resumen(cuenta, c, desde, rows) + fraseAuto();
  };
  wrap.addEventListener('input', refresh);
  wrap.addEventListener('change', refresh);

  /* la cuenta, en seco: no cambia nada; es lo que pinta la tira y el resumen */
  api()
    .aplicarPlantilla(t.id, { agent: agent(), desde, cambios: {}, dry_run: true })
    .then((c) => {
      cuenta = c;
      const sw = q('.strip-wrap');
      sw.removeAttribute('aria-busy');
      sw.innerHTML = tira(t, rows, from, desde, c);
      save.disabled = false;
      refresh();
    })
    .catch((e) => {
      q('.strip-wrap').removeAttribute('aria-busy');
      q('.strip-wrap').innerHTML = '';
      q('.preview').textContent = `${tr('No se pudo contar qué días cambian:')} ${humanError(e)}`;
    });

  q('form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const c = cambios();
    const de = q('#fs-de').value,
      a = q('#fs-a').value;
    const fail = (msg, campo) => {
      err.hidden = false;
      err.textContent = msg;
      campo?.focus();
    };
    if (de && a && !durOf(de, a)) return fail(errHora(), q('#fs-a'));
    if (!q('#fs-tit').value.trim()) return fail(tr('El título no puede quedar vacío.'), q('#fs-tit'));
    err.hidden = true;
    const rep = q('#fs-rep');
    const repCambia = rep && rep.value !== (mask ?? '1111111');
    const auto = autoCambia() ? (q('#fs-auto').checked ? 1 : 0) : null;
    if (!Object.keys(c).length && !repCambia && auto === null) {
      toast(tr('No has cambiado nada de la regla.'), 'info');
      return;
    }
    save.disabled = true;
    try {
      let res = null;
      if (Object.keys(c).length) res = await api().aplicarPlantilla(t.id, { agent: agent(), desde, cambios: c });
      /* los días que tocan van por la plantilla (#1512): el motor anula los que ya no tocan y crea los que faltan */
      /* #1513: del día de la ficha en adelante, como el resto del selector (antes empezaba hoy) */
      if (repCambia) await api().patchTicket(t.id, { agent: agent(), dias_semana: rep.value, dias_desde: desde });
      if (auto !== null) await api().patchTicket(t.id, { agent: agent(), autocompleta: auto });
      const n = res?.cambian?.length ?? 0;
      toast(
        res
          ? L(`Guardado del ${dia} en adelante: cambian ${dias(n)}.`, `Saved from ${dia} on: ${dias(n)} change.`)
          : repCambia
            ? tr('Cambiados los días en que se repite.')
            : auto
              ? tr('Desde ahora se marcará hecha sola al acabar su hora.')
              : tr('Desde ahora habrá que marcarla hecha a mano.'),
        'ok',
      );
      ctx.onChanged?.({ pos: 'dia', lastApply: res });
    } catch (e2) {
      rechazo(e2);
      save.disabled = false;
    }
  });
  q('[data-cancel]').addEventListener('click', () => ctx.onChanged?.({ pos: 'dia', soloRepintar: true }));
  q('[data-stop]').addEventListener('click', () =>
    confirmarFin(wrap.querySelector('.ficha-rep__stop'), {
      dry: () => api().terminarPlantilla(t.id, { agent: agent(), desde, dry_run: true }),
      run: () => api().terminarPlantilla(t.id, { agent: agent(), desde }),
      texto: (n, r) =>
        L(
          `¿Dejar de repetirla? Se quitan <b>${esc(dias(n))}</b>${esc(r)}. Los días anteriores se quedan como historial.`,
          `Stop repeating it? <b>${esc(dias(n))}</b> are removed${esc(r)}. The earlier days stay as history.`,
        ),
      boton: (n) => L(`Dejar de repetirla (${dias(n)})`, `Stop repeating it (${dias(n)})`),
      ok: (n) =>
        L(
          `Ya no se repite del ${dia} en adelante: ${dias(n)} quitados.`,
          `No longer repeats from ${dia} on: ${dias(n)} removed.`,
        ),
      desde,
      ctx,
    }),
  );
  q('[data-conv]').addEventListener('click', () => convertir(wrap.querySelector('.ficha-rep__conv'), t, ctx));
  return wrap;
}

/* «¿Borrar…? Desaparecen 17 días, del jueves 10 al 1 de enero» → botón con la cuenta */
async function confirmarFin(slot, { dry, run, texto, boton, ok, desde, ctx }) {
  const prev = slot.innerHTML;
  slot.innerHTML = `<p class="confirm" aria-live="polite">${esc(tr('Contando los días…'))}</p>`;
  let r;
  try {
    r = await dry();
  } catch (e) {
    rechazo(e);
    slot.innerHTML = prev;
    return;
  }
  const lista = r.se_anulan ?? [];
  const n = lista.length;
  const rango = n ? `, ${rangoTexto(lista[0].fecha, lista.at(-1).fecha, desde)}` : '';
  slot.innerHTML = `
    <p class="confirm">${texto(n, rango)}</p>
    <div class="acts"><button type="button" class="btn btn--danger-fill" data-yes>${esc(boton(n))}</button><button type="button" class="btn btn--ghost" data-no>${esc(tr('Cancelar'))}</button></div>`;
  slot.querySelector('[data-yes]').focus();
  slot
    .querySelector('[data-no]')
    .addEventListener('click', () => ctx.onChanged?.({ pos: 'serie', soloRepintar: true }));
  slot.querySelector('[data-yes]').addEventListener('click', async (e) => {
    e.currentTarget.disabled = true;
    await llamar(run, (res) => ok((res?.se_anulan ?? lista).length), ctx, { close: true });
  });
}

/* ============================================================
   Franja · «solo este día»: mover o quitar ese día
   ============================================================ */
function franjaDia(t, f, ctx) {
  const dia = diaNombre(f.fecha);
  const fin = endOf(f.hora, f.duracion_min);
  const d = new Date(f.fecha + 'T00:00:00');
  const cuando = L(`${dia} ${mesCorto(d.getMonth())}`, `${dia} ${mesCorto(d.getMonth())}`);
  const wrap = document.createElement('div');
  wrap.innerHTML = `
    <p class="ficha__when">${esc(cuando)} · ${esc(f.hora ?? '')}–${esc(fin)} · ${esc(f.owner ?? '')}</p>
    <p class="ficha__plain">${esc(tr('Tiempo protegido. No se marca como hecho y nunca vence.'))}<span data-timbre></span></p>
    <form class="ficha-rep__form ficha-rep__move" hidden novalidate>
      <div class="ff"><label for="ff-fecha">${esc(tr('Día'))}</label><input id="ff-fecha" type="date" class="in in--date" value="${esc(f.fecha)}"></div>
      <div class="ff"><label for="ff-de">${esc(tr('Hora'))}</label><div class="row"><input id="ff-de" type="time" class="in in--time" value="${esc(f.hora ?? '')}" aria-label="${esc(tr('Hora de inicio'))}"><span class="dash">–</span><input id="ff-a" type="time" class="in in--time" value="${esc(fin)}" aria-label="${esc(tr('Hora de fin'))}"></div></div>
      <p class="ficha-rep__err" role="alert" hidden></p>
      <div class="acts"><button type="submit" class="btn btn--main">${esc(tr('Guardar este día'))}</button><button type="button" class="btn btn--ghost" data-cancel>${esc(tr('Cancelar'))}</button></div>
    </form>
    <div class="acts" data-main>
      <button type="button" class="btn btn--ghost" data-mover>${esc(tr('Mover este día'))}</button>
      <button type="button" class="btn btn--danger" data-quitar>${esc(tr('Quitar este día'))}</button>
    </div>
    <p class="scope">${esc(tr('Los demás días no se tocan.'))}</p>`;
  const q = (s) => wrap.querySelector(s);
  timbreFrase(t, f, q('[data-timbre]'));
  const form = q('.ficha-rep__move');
  q('[data-mover]').addEventListener('click', () => {
    form.hidden = false;
    q('[data-main]').hidden = true;
    q('#ff-de').focus();
  });
  q('[data-cancel]').addEventListener('click', () => {
    form.hidden = true;
    q('[data-main]').hidden = false;
  });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const err = q('.ficha-rep__err');
    const fe = q('#ff-fecha').value,
      de = q('#ff-de').value,
      a = q('#ff-a').value;
    const dur = de && a ? durOf(de, a) : null;
    if (de && a && !dur) {
      err.hidden = false;
      err.textContent = errHora();
      return;
    }
    err.hidden = true;
    const body = { agent: agent() };
    if (fe && fe !== f.fecha) body.fecha = fe;
    if (de && de !== f.hora) body.hora = de;
    if (dur && dur !== Number(f.duracion_min)) body.duracion_min = dur;
    if (Object.keys(body).length === 1) {
      toast(tr('No has cambiado nada de este día.'), 'info');
      return;
    }
    await llamar(
      () => api().patchFicha(f.id, body),
      L(`Movida solo el ${dia}. Los demás días no se tocan.`, `Moved for ${dia} only. The other days are not touched.`),
      ctx,
    );
  });
  q('[data-quitar]').addEventListener('click', () =>
    llamar(
      () => api().anularFicha(f.id, { agent: agent() }),
      L(`Quitado el ${dia}. Los demás días no se tocan.`, `${dia} removed. The other days are not touched.`),
      ctx,
      { close: true },
    ),
  );
  return wrap;
}

/* «A las 12:00 el timbre lo recuerda como invitación, no como trabajo.» solo si es verdad (tiempo libre) */
async function timbreFrase(t, f, el) {
  try {
    const tareas = (await api().settings())?.timbre_tiempo_libre?.tareas ?? [];
    if (tareas.map(Number).includes(Number(t.id)))
      el.textContent = ` ${L(`A las ${f.hora} el timbre lo recuerda como invitación, no como trabajo.`, `At ${f.hora} the bell rings it as an invitation, not as work.`)}`;
  } catch {
    /* sin ajustes no se dice nada: mejor callar que mentir */
  }
}

/* ============================================================
   Franja · «del jueves 10 en adelante»: cambiar (hora y días) o borrar
   ============================================================ */
function franjaSerie(t, f, ctx) {
  const dia = diaNombre(f.fecha);
  const desde = f.fecha;
  const hora0 = t.preferred_time ?? f.hora ?? '';
  const dur0 = Number(t.duration_min ?? f.duracion_min ?? 60);
  const mask = t.dias_semana && t.dias_semana.length === 7 ? t.dias_semana : '1111111';
  const wrap = document.createElement('div');
  wrap.innerHTML = `
    <p class="ficha__when">${esc(repiteTexto({ ...t, dias_semana: mask }))} · ${esc(hora0)}–${esc(endOf(hora0, dur0))}</p>
    <form class="ficha-rep__form" novalidate>
      <div class="ff"><label for="fz-de">${esc(tr('Hora'))}</label><div class="row"><input id="fz-de" type="time" class="in in--time" value="${esc(hora0)}" aria-label="${esc(tr('Hora de inicio'))}"><span class="dash">–</span><input id="fz-a" type="time" class="in in--time" value="${esc(endOf(hora0, dur0))}" aria-label="${esc(tr('Hora de fin'))}"></div></div>
      <div class="ff"><span class="ff__label" id="fz-dias-l">${esc(tr('Días'))}</span>${chips(mask, 'fz-dias-l')}</div>
      <p class="ficha-rep__err" role="alert" hidden></p>
      <div class="acts">
        <button type="submit" class="btn btn--main">${esc(L(`Guardar del ${dia} en adelante`, `Save from ${dia} on`))}</button>
        <button type="button" class="btn btn--ghost" data-cancel>${esc(tr('Cancelar'))}</button>
      </div>
      <div class="ficha-rep__stop">
        <p class="scope"><button type="button" class="link link--danger" data-borrar>${esc(L(`Borrar la franja del ${dia} en adelante`, `Delete the slot from ${dia} on`))}</button>: ${esc(tr('los días anteriores se quedan como estaban.'))}</p>
      </div>
      <div class="ficha-rep__conv">
        <p class="scope"><button type="button" class="link link--quiet" data-conv>${esc(tr('Convertirla en tarea'))}</button></p>
      </div>
    </form>`;
  const q = (s) => wrap.querySelector(s);
  wireChips(wrap);
  q('form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const err = q('.ficha-rep__err');
    const de = q('#fz-de').value,
      a = q('#fz-a').value;
    const dur = de && a ? durOf(de, a) : null;
    if (!de || !dur) {
      err.hidden = false;
      err.textContent = errHora();
      return;
    }
    const m = maskOf(wrap);
    if (!m.includes('1')) {
      err.hidden = false;
      err.textContent = tr('Elige al menos un día.');
      return;
    }
    err.hidden = true;
    const c = {};
    if (de !== hora0) c.preferred_time = de;
    if (dur !== dur0) c.duration_min = dur;
    if (!Object.keys(c).length && m === mask) {
      toast(tr('No has cambiado nada de la franja.'), 'info');
      return;
    }
    try {
      let res = null;
      if (Object.keys(c).length) res = await api().aplicarPlantilla(t.id, { agent: agent(), desde, cambios: c });
      if (m !== mask) await api().patchTicket(t.id, { agent: agent(), dias_semana: m, dias_desde: desde });
      const n = res?.cambian?.length ?? 0;
      toast(
        res
          ? L(`Franja cambiada del ${dia} en adelante: ${dias(n)}.`, `Slot changed from ${dia} on: ${dias(n)}.`)
          : tr('Cambiados los días de la franja.'),
        'ok',
      );
      ctx.onChanged?.({ pos: 'dia' });
    } catch (e2) {
      rechazo(e2);
    }
  });
  q('[data-cancel]').addEventListener('click', () => ctx.onChanged?.({ pos: 'dia', soloRepintar: true }));
  q('[data-borrar]').addEventListener('click', () =>
    confirmarFin(wrap.querySelector('.ficha-rep__stop'), {
      dry: () => api().borrarFranja(t.id, { agent: agent(), desde, dry_run: true }),
      run: () => api().borrarFranja(t.id, { agent: agent(), desde }),
      texto: (n, r) =>
        L(
          `¿Borrar la franja? Desaparecen <b>${esc(dias(n))}</b>${esc(r)}. Los días anteriores se quedan como estaban.`,
          `Delete the slot? <b>${esc(dias(n))}</b> disappear${esc(r)}. The earlier days stay as they were.`,
        ),
      boton: (n) => L(`Borrar ${dias(n)}`, `Delete ${dias(n)}`),
      ok: (n) => L(`Franja borrada del ${dia} en adelante: ${dias(n)}.`, `Slot deleted from ${dia} on: ${dias(n)}.`),
      desde,
      ctx,
    }),
  );
  q('[data-conv]').addEventListener('click', () => convertir(wrap.querySelector('.ficha-rep__conv'), t, ctx));
  return wrap;
}

/* ---------- chips de días L M X J V S D (checkbox con aspecto de chip: teclado y lector gratis) ---------- */
export function chips(mask, labelledby) {
  return `<div class="chips" role="group" aria-labelledby="${labelledby}">${[0, 1, 2, 3, 4, 5, 6]
    .map(
      (i) =>
        `<label class="chip"><input type="checkbox" value="${i}"${mask[i] === '1' ? ' checked' : ''} aria-label="${esc(diaDeMascara(i))}"><span aria-hidden="true">${esc(diaLetra(i).toUpperCase())}</span></label>`,
    )
    .join('')}</div>`;
}
export function wireChips(root) {
  root.querySelectorAll('.chip input').forEach((i) => {
    const sync = () => i.closest('.chip').classList.toggle('on', i.checked);
    i.addEventListener('change', sync);
    sync();
  });
}
export function maskOf(root) {
  const m = ['0', '0', '0', '0', '0', '0', '0'];
  root.querySelectorAll('.chip input').forEach((i) => {
    if (i.checked) m[Number(i.value)] = '1';
  });
  return m.join('');
}

/* la píldora de la cabecera: «Se repite» o «Franja» */
export function kindPill(t) {
  return t.tipo === 'franja'
    ? `<span class="ficha__kind ficha__kind--franja">${franjaIcon(t.title)}${esc(tr('Franja'))}</span>`
    : `<span class="ficha__kind">${ICON_REP}${esc(tr('Se repite'))}</span>`;
}

/* ============================================================
   «Nueva franja»: nombre, de quién (cualquiera de la casa), días, hora
   de–a y timbre. Se crean sus días de las próximas cuatro semanas.
   Pepe crea las de todos; cada uno, las suyas: si no, el 403 se enseña
   bajo el formulario, que no se cierra. Resuelve el resultado o null.
   ============================================================ */
function diasTexto(m) {
  if (m === '1111100') return L('de lunes a viernes', 'Monday to Friday');
  if (m === '1111111') return L('todos los días', 'every day');
  if (m === '0000011') return L('los fines de semana', 'on weekends');
  const d = [...m].map((c, i) => (c === '1' ? diaDeMascara(i) : null)).filter(Boolean);
  if (!d.length) return '';
  return L(`los ${enLista(d)}`, `on ${enLista(d)}`);
}

export function nuevaFranjaDialog() {
  const { agent: yo, meta } = getState();
  const gente = meta?.agents ?? [yo];
  const hoy = todayISO();
  const hasta = addDays(hoy, 27);
  return new Promise((resolve) => {
    const modal = openModal(
      `
      <div class="nf__bar mob-only"><b>${esc(tr('Nueva franja'))}</b><button type="button" class="link" data-cancel>${esc(tr('Cancelar'))}</button></div>
      <span class="ficha__kind ficha__kind--franja nf__kind">${franjaIcon('')}${esc(tr('Nueva franja'))}</span>
      <form class="nf" novalidate>
        <div class="ff"><label for="nf-nom">${esc(tr('Nombre'))}</label><input id="nf-nom" class="in" required placeholder="${esc(tr('Descanso, siesta…'))}" autocomplete="off"></div>
        <div class="ff"><label for="nf-own">${esc(tr('De quién'))}</label><select id="nf-own" class="in in--sel">${gente
          .map((a) => `<option value="${esc(a)}"${a === yo ? ' selected' : ''}>${esc(a)}</option>`)
          .join('')}</select></div>
        <div class="ff"><span class="ff__label" id="nf-dias-l">${esc(tr('Días'))}</span>${chips('1111100', 'nf-dias-l')}</div>
        <div class="ff"><label for="nf-de">${esc(tr('Hora'))}</label><div class="row"><input id="nf-de" type="time" class="in in--time" value="14:00" aria-label="${esc(tr('Hora de inicio'))}"><span class="dash">–</span><input id="nf-a" type="time" class="in in--time" value="15:00" aria-label="${esc(tr('Hora de fin'))}"></div></div>
        <div class="ff"><span class="ff__label">${esc(tr('Timbre'))}</span><label class="tog-row"><input type="checkbox" id="nf-tim" class="tog" role="switch" checked><span class="tog-txt"><span class="nf__long">${esc(tr('Avisar al empezar, como invitación'))}</span><span class="nf__short">${esc(tr('Avisar al empezar'))}</span></span></label></div>
        <p class="ficha-rep__err" role="alert" hidden></p>
        <div class="acts"><button type="submit" class="btn btn--main">${esc(tr('Crear franja'))}</button><button type="button" class="btn btn--ghost nf__cancel" data-cancel>${esc(tr('Cancelar'))}</button></div>
        <p class="scope" data-alcance></p>
      </form>`,
      resolve,
      { variant: 'franja' },
    );
    const q = (s) => modal.querySelector(s);
    wireChips(modal);
    const alcance = () => {
      const m = maskOf(modal);
      q('[data-alcance]').textContent = m.includes('1')
        ? L(
            `Se crean sus días ${diasTexto(m)}, del ${diaMes(hoy)} al ${diaMes(hasta)}.`,
            `Its days are created ${diasTexto(m)}, from ${diaMes(hoy)} to ${diaMes(hasta)}.`,
          )
        : tr('Elige al menos un día.');
    };
    modal.addEventListener('change', alcance);
    alcance();
    q('.nf').addEventListener('submit', async (e) => {
      e.preventDefault();
      const err = q('.ficha-rep__err');
      const fail = (msg, campo) => {
        err.hidden = false;
        err.textContent = msg;
        campo?.focus();
      };
      const titulo = q('#nf-nom').value.trim();
      const de = q('#nf-de').value,
        a = q('#nf-a').value;
      const m = maskOf(modal);
      if (!titulo) return fail(tr('Ponle un nombre: «Descanso», «Siesta»…'), q('#nf-nom'));
      if (!m.includes('1')) return fail(tr('Elige al menos un día.'));
      const dur = de && a ? durOf(de, a) : null;
      if (!de || !dur) return fail(errHora(), q('#nf-a'));
      err.hidden = true;
      const btn = q('button[type=submit]');
      btn.disabled = true;
      try {
        const res = await api().crearFranja({
          agent: yo,
          owner: q('#nf-own').value,
          titulo,
          hora: de,
          duracion_min: dur,
          dias_semana: m,
          desde: hoy,
        });
        if (q('#nf-tim').checked) {
          try {
            await api().tiempoLibre({ agent: yo, ticket_id: res.id, libre: true });
          } catch (e2) {
            toast(`${tr('La franja está creada, pero su timbre no:')} ${humanError(e2)}`, 'reject');
          }
        }
        modal.finish(res);
      } catch (e2) {
        btn.disabled = false;
        /* el 403 (no es tuya) y el 400 (un campo mal) se dicen aquí mismo: el formulario no se tira */
        const campo = { hora: '#nf-de', titulo: '#nf-nom', owner: '#nf-own' }[e2?.field];
        fail(humanError(e2), campo ? q(campo) : null);
      }
    });
  });
}
