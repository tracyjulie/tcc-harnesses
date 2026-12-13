// Servidor estatico local e apoio ao Playwright para os avaliadores.
//
// O navegador e o driver sao injetados pelo avaliador (por exemplo,
// `import { chromium } from 'playwright'` dentro de avaliacao/site), para que
// este modulo compartilhado nao dependa da resolucao de modulos de um cenario
// especifico. Toda requisicao fora do servidor local e abortada: a avaliacao
// nunca usa rede externa.

import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';

const TIPOS = Object.freeze({
  '.html': 'text/html; charset=utf-8',
  '.htm': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.cjs': 'text/javascript; charset=utf-8',
  '.ts': 'text/javascript; charset=utf-8',
  '.tsx': 'text/javascript; charset=utf-8',
  '.jsx': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.wasm': 'application/wasm',
  '.txt': 'text/plain; charset=utf-8',
});

function tipoDe(caminho) {
  return TIPOS[path.extname(caminho).toLowerCase()] || 'application/octet-stream';
}

function responder(requisicao, resposta, codigo, corpo, tipo = 'text/plain; charset=utf-8') {
  resposta.writeHead(codigo, {
    'content-type': tipo,
    'cache-control': 'no-store',
    'content-length': Buffer.byteLength(corpo),
  });
  resposta.end(requisicao.method === 'HEAD' ? undefined : corpo);
}

/**
 * Sobe `diretorio` em um servidor HTTP efemero em 127.0.0.1.
 * Devolve a URL base (com barra final) e uma funcao para encerrar.
 */
export async function iniciarServidor(diretorio) {
  const raiz = path.resolve(diretorio);
  const info = fs.statSync(raiz);
  if (!info.isDirectory()) throw new Error(`alvo nao e diretorio: ${raiz}`);

  const servidor = http.createServer((requisicao, resposta) => {
    if (requisicao.method !== 'GET' && requisicao.method !== 'HEAD') {
      responder(requisicao, resposta, 405, 'metodo nao permitido');
      return;
    }

    let relativo;
    try {
      relativo = decodeURIComponent(new URL(requisicao.url, 'http://127.0.0.1').pathname);
    } catch {
      responder(requisicao, resposta, 400, 'url invalida');
      return;
    }

    const destino = path.resolve(raiz, `.${relativo}`);
    if (destino !== raiz && !destino.startsWith(`${raiz}${path.sep}`)) {
      responder(requisicao, resposta, 403, 'fora do alvo');
      return;
    }

    let arquivo = destino;
    try {
      if (fs.statSync(arquivo).isDirectory()) arquivo = path.join(arquivo, 'index.html');
      const conteudo = fs.readFileSync(arquivo);
      responder(requisicao, resposta, 200, conteudo, tipoDe(arquivo));
    } catch {
      responder(requisicao, resposta, 404, 'nao encontrado');
    }
  });

  await new Promise((resolver, rejeitar) => {
    servidor.once('error', rejeitar);
    servidor.listen(0, '127.0.0.1', resolver);
  });

  const { port } = servidor.address();
  return {
    url: `http://127.0.0.1:${port}/`,
    async fechar() {
      await new Promise((resolver) => servidor.close(resolver));
    },
  };
}

/** Abre Chromium headless. O driver e injetado para nao fixar o pacote aqui. */
export async function abrirNavegador(chromium) {
  return chromium.launch({ headless: true });
}

/**
 * Cria um contexto isolado. Qualquer requisicao que nao seja do servidor local
 * (ou de dados embutidos) e abortada, garantindo ausencia de rede externa.
 */
export async function novoContexto(navegador, baseUrl, opcoes = {}) {
  const contexto = await navegador.newContext({
    viewport: { width: 1280, height: 900 },
    locale: 'pt-BR',
    ...opcoes,
  });

  await contexto.route('**/*', (rota) => {
    const url = rota.request().url();
    const permitida =
      url.startsWith(baseUrl) ||
      url.startsWith('data:') ||
      url.startsWith('blob:') ||
      url.startsWith('about:');
    if (permitida) return rota.continue();
    return rota.abort('blockedbyclient');
  });

  return contexto;
}

/**
 * Abre a pagina inicial e coleta erros de console/pagina para o criterio S01.
 * Nao espera `networkidle`: a pagina e estatica e a rede externa esta bloqueada.
 */
export async function abrirPagina(contexto, baseUrl, { timeout = 20000 } = {}) {
  const pagina = await contexto.newPage();
  const erros = [];

  pagina.on('pageerror', (erro) => erros.push(`pageerror: ${erro.message}`));
  pagina.on('console', (mensagem) => {
    if (mensagem.type() === 'error') erros.push(`console: ${mensagem.text()}`);
  });
  pagina.on('requestfailed', (requisicao) => {
    const url = requisicao.url();
    if (url.endsWith('/favicon.ico')) return;
    erros.push(`requestfailed: ${url} (${requisicao.failure()?.errorText || 'falha'})`);
  });

  const resposta = await pagina.goto(baseUrl, { waitUntil: 'load', timeout });
  await pagina.waitForTimeout(100);
  return { pagina, resposta, erros };
}
