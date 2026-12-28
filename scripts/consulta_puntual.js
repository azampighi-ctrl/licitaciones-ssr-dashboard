#!/usr/bin/env node
// Consulta puntual (no forma parte del barrido diario): licitaciones de un organismo en todos
// los estados, por fecha de publicación, filtradas por texto. No toca data/.
// Uso: MP_TICKET=xxx node scripts/consulta_puntual.js --organismo "municipalidad de providencia"
//        --desde 2026-10-28 --hasta 2026-12-28 --texto "aviaci|bicentenario|fuente" --salida consultas/x.json
"use strict";
const fs = require("fs");
const path = require("path");
const A = process.argv.slice(2);
const arg = (k, d) => { const i = A.indexOf("--" + k); return i >= 0 ? A[i + 1] : d; };
const TICKET = process.env.MP_TICKET || "";
const BASE = "https://api.mercadopublico.cl/servicios/v1/publico";
const norm = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const ESTADOS = { 5: "Publicada", 6: "Cerrada", 7: "Desierta", 8: "Adjudicada", 18: "Revocada", 19: "Suspendida" };
let peticiones = 0;
async function get(ruta, params, intentos = 4) {
  const q = new URLSearchParams({ ...params, ticket: TICKET });
  for (let i = 1; i <= intentos; i++) {
    await dormir(1200 * (i === 1 ? 1 : i * 2));
    peticiones++;
    try {
      const r = await fetch(`${BASE}/${ruta}?${q}`, { headers: { Accept: "application/json" } });
      const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch {}
      if (r.ok && j && !j.Codigo) return j;
      if (i === intentos) throw new Error(`API ${r.status}: ${(j && j.Mensaje) || t.slice(0, 160)}`);
    } catch (e) { if (i === intentos) throw e; }
  }
}
(async () => {
  if (!TICKET) throw new Error("Falta MP_TICKET");
  const org = norm(arg("organismo", "municipalidad de providencia"));
  const re = new RegExp(norm(arg("texto", "aviaci|bicentenario|fuente")));
  const hasta = new Date(arg("hasta") + "T12:00:00Z"), desde = new Date(arg("desde") + "T12:00:00Z");
  // 1. Código del organismo
  const comp = await get("Empresas/BuscarComprador", {});
  const lista = comp.listaEmpresas || comp.Listado || [];
  const cods = lista.filter((e) => norm(e.NombreEmpresa).includes(org)).map((e) => ({ codigo: e.CodigoEmpresa, nombre: e.NombreEmpresa }));
  console.log("Organismos que coinciden:", JSON.stringify(cods));
  if (!cods.length) throw new Error("No se encontró el organismo");
  // 2. Listado por día y organismo (todos los estados)
  const todas = new Map();
  for (const o of cods) {
    for (let d = new Date(desde); d <= hasta; d = new Date(d.getTime() + 86400000)) {
      const s = d.toISOString().slice(0, 10).split("-");
      const j = await get("licitaciones.json", { fecha: `${s[2]}${s[1]}${s[0]}`, CodigoOrganismo: o.codigo });
      for (const l of j.Listado || []) todas.set(l.CodigoExterno, { ...l, publicadaDia: `${s[2]}-${s[1]}-${s[0]}`, organismo: o.nombre });
    }
  }
  console.log(`Licitaciones del organismo en el período: ${todas.size}`);
  // 3. Detalle de cada una y filtro de texto
  const salida = [], errores = [];
  for (const [id, l] of todas) {
    try {
      const d = ((await get("licitaciones.json", { codigo: id })).Listado || [])[0];
      if (!d) { errores.push(id); continue; }
      const items = ((d.Items || {}).Listado || []).map((i) => [i.Categoria, i.NombreProducto, i.Descripcion].filter(Boolean).join(" · "));
      const texto = norm([d.Nombre, d.Descripcion, ...items].join(" "));
      const F = d.Fechas || {};
      salida.push({
        coincide: re.test(texto), id, nombre: d.Nombre, estado: ESTADOS[d.CodigoEstado] || d.Estado,
        organismo: (d.Comprador || {}).NombreOrganismo, unidad: (d.Comprador || {}).NombreUnidad,
        publicacion: F.FechaPublicacion, cierre: F.FechaCierre, adjudicacion: F.FechaAdjudicacion || null,
        monto_estimado: d.MontoEstimado || null, tipo: d.Tipo, descripcion: String(d.Descripcion || "").slice(0, 1200), items: items.slice(0, 6),
        link: `https://www.mercadopublico.cl/Procurement/Modules/RFB/DetailsAcquisition.aspx?idlicitacion=${id}`,
      });
    } catch (e) { errores.push(`${id}: ${e.message}`); }
  }
  const out = arg("salida", "consultas/consulta.json");
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, JSON.stringify({ generado: new Date().toISOString(), parametros: { organismo: org, desde: arg("desde"), hasta: arg("hasta"), texto: arg("texto") }, peticiones, total_organismo: todas.size, errores, resultados: salida }, null, 1));
  console.log(`Coinciden con el texto: ${salida.filter((x) => x.coincide).length} de ${salida.length}; errores: ${errores.length}; peticiones: ${peticiones}`);
  for (const x of salida.filter((x) => x.coincide)) console.log(`- ${x.id} | ${x.estado} | pub ${x.publicacion} | cierre ${x.cierre} | ${x.nombre}`);
})().catch((e) => { console.error(e.message); process.exit(1); });
