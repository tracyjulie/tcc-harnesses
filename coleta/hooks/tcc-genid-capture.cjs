'use strict';
// Hook de captura de gen_id do 9router.
// Carregado por NODE_OPTIONS=--require no processo do servidor.
// Grava apenas {timestamp, endpoint, gen_id} em JSONL; nunca cabecalhos,
// prompt, corpo da resposta ou chave.
const fs = require('fs');
const path = require('path');
const http = require('http');

const DIR = process.env.TCC_GENID_DIR
  || path.join(process.env.HOME || '.', '.9router', 'observabilidade');
const DEST = path.join(DIR, 'genids.jsonl');
const DEBUG = process.env.TCC_GENID_DEBUG === '1';
const DBG = path.join(DIR, 'hook-debug.jsonl');
const ENDPOINT_RE = /\/(v1\/(?:chat\/completions|messages|responses))(?:[?#]|$)/;
const GEN_RE = /gen-[A-Za-z0-9-]+/g;
const LIMITE_BYTES = 512 * 1024;
const CAUDA = 160;

try { fs.mkdirSync(DIR, { recursive: true, mode: 0o700 }); } catch (e) {}

function anexar(destino, obj) {
  try {
    fs.appendFileSync(destino, JSON.stringify(obj) + '\n',
                      { encoding: 'utf8', mode: 0o600 });
  } catch (e) {}
}

function gravar(endpoint, genId) {
  anexar(DEST, {
    timestamp: new Date().toISOString(),
    endpoint: endpoint,
    gen_id: genId,
  });
}

function tipoChunk(chunk) {
  if (typeof chunk === 'string') return 'string';
  if (Buffer.isBuffer(chunk)) return 'buffer';
  if (ArrayBuffer.isView(chunk)) return chunk.constructor.name;
  if (chunk instanceof ArrayBuffer) return 'arraybuffer';
  return typeof chunk;
}

// O Next entrega os chunks de streaming como Uint8Array, nao como Buffer.
// A conversao precisa cobrir string, Buffer, Uint8Array e ArrayBuffer.
function paraTexto(chunk) {
  if (typeof chunk === 'string') return chunk;
  if (Buffer.isBuffer(chunk)) return chunk.toString('utf8');
  if (ArrayBuffer.isView(chunk)) {
    return Buffer.from(chunk.buffer, chunk.byteOffset, chunk.byteLength)
      .toString('utf8');
  }
  if (chunk instanceof ArrayBuffer) {
    return Buffer.from(chunk).toString('utf8');
  }
  return String(chunk);
}

function estado(res, req) {
  if (!res.__tccGenId) {
    const url = String((req && (req.originalUrl || req.url)) || '');
    const m = ENDPOINT_RE.exec(url);
    res.__tccGenId = {
      url: url,
      endpoint: m ? m[1] : null,
      buf: '',
      bytes: 0,
      ids: new Set(),
      tipo: null,
    };
    if (DEBUG) {
      anexar(DBG, { evento: 'requisicao', url: url,
                    endpoint: res.__tccGenId.endpoint, pid: process.pid,
                    origem: req ? 'createServer' : 'prototype',
                    ts: new Date().toISOString() });
    }
  }
  return res.__tccGenId;
}

function examinar(res, chunk) {
  const st = res.__tccGenId;
  if (!st || !st.endpoint) return;
  if (st.bytes >= LIMITE_BYTES) return;
  let texto;
  try {
    texto = paraTexto(chunk);
  } catch (e) {
    return;
  }
  const trecho = st.buf + texto;
  st.buf = trecho.slice(-CAUDA);
  st.bytes += texto.length;
  GEN_RE.lastIndex = 0;
  let m;
  while ((m = GEN_RE.exec(trecho)) !== null) {
    const genId = m[0];
    if (!st.ids.has(genId)) {
      st.ids.add(genId);
      gravar(st.endpoint, genId);
    }
  }
}

function instrumentar(res, req) {
  try {
    estado(res, req);
    if (res.__tccInstrumentado) return;
    res.__tccInstrumentado = true;
    const escrever = res.write;
    const encerrar = res.end;
    res.write = function (chunk, encoding, cb) {
      try {
        if (DEBUG && this.__tccGenId && !this.__tccGenId.tipo) {
          this.__tccGenId.tipo = tipoChunk(chunk);
        }
        examinar(this, chunk);
      } catch (e) {}
      return escrever.apply(this, arguments);
    };
    res.end = function (chunk, encoding, cb) {
      try {
        if (DEBUG && this.__tccGenId && !this.__tccGenId.tipo &&
            chunk !== undefined && chunk !== null) {
          this.__tccGenId.tipo = tipoChunk(chunk);
        }
        if (chunk !== undefined && chunk !== null) examinar(this, chunk);
        if (DEBUG && this.__tccGenId) {
          anexar(DBG, {
            evento: 'fim',
            url: this.__tccGenId.url,
            endpoint: this.__tccGenId.endpoint,
            bytes: this.__tccGenId.bytes,
            tipo: this.__tccGenId.tipo,
            ids: Array.from(this.__tccGenId.ids),
            pid: process.pid,
            ts: new Date().toISOString(),
          });
        }
      } catch (e) {}
      return encerrar.apply(this, arguments);
    };
  } catch (e) {}
}

const criarServidor = http.createServer;
http.createServer = function (...args) {
  const indice = args.findIndex((a) => typeof a === 'function');
  if (indice >= 0) {
    const manipulador = args[indice];
    args[indice] = function (req, res) {
      instrumentar(res, req);
      return manipulador(req, res);
    };
  }
  return criarServidor.apply(this, args);
};

// Fallback para respostas que nao passam pelo wrapper acima.
const escreverProto = http.ServerResponse.prototype.write;
const encerrarProto = http.ServerResponse.prototype.end;
http.ServerResponse.prototype.write = function (chunk, encoding, cb) {
  try {
    if (!this.__tccInstrumentado && !this.__tccGenId) estado(this, this.req);
    if (!this.__tccInstrumentado) examinar(this, chunk);
  } catch (e) {}
  return escreverProto.apply(this, arguments);
};
http.ServerResponse.prototype.end = function (chunk, encoding, cb) {
  try {
    if (!this.__tccInstrumentado && !this.__tccGenId) estado(this, this.req);
    if (!this.__tccInstrumentado && chunk !== undefined && chunk !== null) {
      examinar(this, chunk);
    }
  } catch (e) {}
  return encerrarProto.apply(this, arguments);
};
