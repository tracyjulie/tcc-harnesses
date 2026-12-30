#!/usr/bin/env node
// Avaliador do site (S01-S10) pela interface.
//
// Uso:
//   node avaliacao/site/rodar.mjs --alvo <diretorio> --saida <test-results.json>
//                                 [--run-id <ID>] [--timeout <ms>]
//
// O alvo e servido em 127.0.0.1 por um servidor efemero; toda requisicao externa
// e bloqueada. A avaliacao observa DOM, localStorage (somente onde o criterio
// exige persistencia) e a resposta HTTP inicial. Nao le estado interno do app.
//
// Excecao, timeout ou falha do navegador produzem ERRO_AVALIADOR e codigo de
// saida diferente de zero. Um comportamento observado e violado produz FAIL com
// codigo de saida zero.

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { chromium } from 'playwright';

import {
  abrirNavegador,
  abrirPagina,
  iniciarServidor,
  novoContexto,
} from './lib/navegador.mjs';
import {
  IDS_SITE,
  codigoSaida,
  contarEstados,
  erroAvaliador,
  falhou,
  montarTestResults,
  naoObservado,
  passou,
} from './lib/estados.mjs';

const EVALUATOR_VERSION = '1.0.5';
const RUBRIC_VERSION = '1.1';
const TIMEOUT_CRITERIO_PADRAO = 30000;

class FalhaCriterio extends Error {}

function exigir(condicao, mensagem) {
  if (!condicao) throw new FalhaCriterio(mensagem);
}

function comTimeout(promessa, ms, rotulo) {
  let timer;
  const limite = new Promise((_, rejeitar) => {
    timer = setTimeout(() => {
      rejeitar(new Error(`timeout de ${ms} ms no criterio ${rotulo}`));
    }, ms);
  });
  return Promise.race([promessa, limite]).finally(() => clearTimeout(timer));
}

function lerArgumentos(argv) {
  const opcoes = {};
  const chaves = new Set(['--alvo', '--saida', '--run-id', '--timeout']);
  const booleanas = new Set(['--sem-instalar']);
  for (let i = 0; i < argv.length; i += 1) {
    const argumento = argv[i];
    if (argumento === '--ajuda' || argumento === '-h') {
      opcoes.ajuda = true;
      continue;
    }
    if (booleanas.has(argumento)) {
      opcoes[argumento.slice(2)] = true;
      continue;
    }
    if (chaves.has(argumento)) {
      const valor = argv[i + 1];
      if (valor === undefined || valor.startsWith('--')) {
        throw new Error(`valor ausente para ${argumento}`);
      }
      opcoes[argumento.slice(2)] = valor;
      i += 1;
      continue;
    }
    const igual = /^(--[a-z-]+)=(.+)$/.exec(argumento);
    if (igual && chaves.has(igual[1])) {
      opcoes[igual[1].slice(2)] = igual[2];
      continue;
    }
    throw new Error(`argumento desconhecido: ${argumento}`);
  }
  return opcoes;
}

function runIdPadrao(alvo) {
  const partes = path.resolve(alvo).split(path.sep).filter(Boolean);
  const identificador = partes
    .slice(-2)
    .join('-')
    .toUpperCase()
    .replace(/[^A-Z0-9.-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '') || 'ALVO';
  return `SITE-${identificador}-P1-R1`;
}

function rodarComando(comando, argumentos, { cwd, timeout }) {
  return new Promise((resolver) => {
    let saida = '';
    let erro = '';
    let terminado = false;

    const processo = spawn(comando, argumentos, {
      cwd,
      shell: process.platform === 'win32',
      windowsHide: true,
    });

    const concluir = (codigo) => {
      if (terminado) return;
      terminado = true;
      clearTimeout(timer);
      resolver({ codigo, saida, erro });
    };

    const timer = setTimeout(() => {
      processo.kill();
      erro += `\ntimeout de ${timeout} ms`;
      concluir(124);
    }, timeout);

    processo.stdout.on('data', (dados) => { saida += dados.toString(); });
    processo.stderr.on('data', (dados) => { erro += dados.toString(); });
    processo.on('error', (falha) => {
      erro += `\n${falha.message}`;
      concluir(127);
    });
    processo.on('close', (codigo) => concluir(codigo ?? 1));
  });
}

async function tentarVersaoNpm(cwd) {
  const resultado = await rodarComando('npm', ['--version'], { cwd, timeout: 30000 });
  if (resultado.codigo !== 0) return null;
  return resultado.saida.trim().split('\n').pop() || null;
}

function descreverErro(resultado) {
  const texto = (resultado.erro || resultado.saida || '').trim();
  const ultimas = texto ? texto.split('\n').slice(-6).join(' | ') : 'sem saida';
  return `codigo ${resultado.codigo}: ${ultimas}`;
}

function servirDistOu(diretorio) {
  const dist = path.join(diretorio, 'dist');
  return fs.existsSync(path.join(dist, 'index.html')) ? dist : diretorio;
}

/**
 * Prepara o alvo em uma copia temporaria, nunca no snapshot:
 * npm ci (somente quando ha dependencias declaradas) e npm run build.
 * Devolve o diretorio a servir, o registro `preparo` e a falha de preparo
 * (que vira S01=FAIL, com o erro real do comando).
 */
async function prepararAlvo(alvo, semInstalar) {
  const preparo = {
    instalou: false,
    buildou: false,
    comando: null,
    versao_npm: await tentarVersaoNpm(alvo),
  };

  const pacote = path.join(alvo, 'package.json');
  if (!fs.existsSync(pacote)) {
    return { preparo, falha: null, diretorioServido: servirDistOu(alvo), temporario: null };
  }

  let manifesto;
  try {
    manifesto = JSON.parse(fs.readFileSync(pacote, 'utf8'));
  } catch (erro) {
    return {
      preparo,
      falha: `package.json invalido: ${erro.message}`,
      diretorioServido: servirDistOu(alvo),
      temporario: null,
    };
  }

  const script = manifesto?.scripts?.build;
  if (typeof script !== 'string' || script.trim() === '') {
    return { preparo, falha: null, diretorioServido: servirDistOu(alvo), temporario: null };
  }

  if (semInstalar) {
    return { preparo, falha: null, diretorioServido: servirDistOu(alvo), temporario: null };
  }

  const temporario = fs.mkdtempSync(path.join(os.tmpdir(), 'avaliacao-site-'));
  const copia = path.join(temporario, 'alvo');
  fs.cpSync(alvo, copia, {
    recursive: true,
    filter: (origem) => path.basename(origem) !== 'node_modules',
  });

  const temDependencias = Boolean(
    Object.keys(manifesto.dependencies || {}).length ||
    Object.keys(manifesto.devDependencies || {}).length,
  );
  const comandos = [];

  if (temDependencias) {
    const ci = await rodarComando('npm', ['ci', '--no-audit', '--no-fund'], {
      cwd: copia,
      timeout: 300000,
    });
    comandos.push('npm ci --no-audit --no-fund');
    if (ci.codigo !== 0) {
      preparo.comando = comandos.join(' && ');
      return {
        preparo,
        falha: `npm ci falhou (${descreverErro(ci)})`,
        diretorioServido: copia,
        temporario,
      };
    }
    preparo.instalou = true;
  } else {
    // Sem dependencias declaradas nao ha o que instalar; o build ainda roda.
    comandos.push('npm ci --no-audit --no-fund (dispensado: sem dependencias)');
  }

  const build = await rodarComando('npm', ['run', 'build'], {
    cwd: copia,
    timeout: 300000,
  });
  comandos.push('npm run build');
  preparo.comando = comandos.join(' && ');

  if (build.codigo !== 0) {
    return {
      preparo,
      falha: `npm run build falhou (${descreverErro(build)})`,
      diretorioServido: copia,
      temporario,
    };
  }

  preparo.buildou = true;
  return {
    preparo,
    falha: null,
    diretorioServido: servirDistOu(copia),
    temporario,
  };
}

async function textosVisiveis(locator) {
  return locator.evaluateAll((elementos) =>
    elementos
      .filter((elemento) => {
        const estilo = getComputedStyle(elemento);
        const caixa = elemento.getBoundingClientRect();
        return (
          !elemento.hidden &&
          estilo.display !== 'none' &&
          estilo.visibility !== 'hidden' &&
          caixa.width > 0 &&
          caixa.height > 0
        );
      })
      .map((elemento) => elemento.innerText.trim())
      .filter(Boolean),
  );
}

function limparRotulo(texto) {
  return String(texto || '')
    .replace(/\s*\d+\s*$/, '')
    .replace(/\s+/g, ' ')
    .trim();
}

async function localizarSecaoProgramacao(pagina) {
  const secoes = await pagina.evaluate(() =>
    [...document.querySelectorAll('section')].map((secao, indice) => ({
      indice,
      id: secao.id || '',
      classe: String(secao.className || ''),
      titulo: (secao.querySelector('h1, h2, h3')?.innerText || '').trim(),
      cartoes: secao.querySelectorAll('article, li').length,
    })),
  );

  const prioridades = [
    (item) => /program|agenda|schedule|talk/i.test(`${item.id} ${item.classe}`),
    (item) => /programa|agenda|trilha/i.test(item.titulo),
    (item) => /palestras?\b/i.test(`${item.id} ${item.classe} ${item.titulo}`),
  ];

  let escolhida = null;
  for (const prioridade of prioridades) {
    escolhida = secoes.find(prioridade);
    if (escolhida) break;
  }
  if (!escolhida) {
    escolhida = [...secoes].sort((a, b) => b.cartoes - a.cartoes)[0] || null;
  }
  if (!escolhida) throw new FalhaCriterio('secao de programacao ausente');

  return escolhida.id
    ? pagina.locator(`[id="${escolhida.id}"]`).first()
    : pagina.locator('section').nth(escolhida.indice);
}

// S04 observa apenas cartoes: article/li de primeiro nivel (sem subitens de
// lista aninhados), visiveis e que nao sejam apenas cabecalhos de grupo. A
// visibilidade cobre hidden, display:none, visibility:hidden e caixa sem area,
// tanto no proprio no quanto em um ancestral.
function normalizarTrilha(texto) {
  return String(texto || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

function contemTrilha(textoNormalizado, alvoNormalizado) {
  if (!alvoNormalizado) return false;
  return ` ${textoNormalizado} `.includes(` ${alvoNormalizado} `);
}

async function cartoesVisiveisDaSecao(secao) {
  return secao.evaluate((raiz) => {
    const normalizar = (texto) => String(texto || '')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, ' ')
      .trim();

    const visivel = (elemento) => {
      if (elemento.hidden) return false;
      const estilo = getComputedStyle(elemento);
      if (
        estilo.display === 'none'
        || estilo.visibility === 'hidden'
        || estilo.visibility === 'collapse'
      ) return false;
      const caixa = elemento.getBoundingClientRect();
      return caixa.width > 0.5 && caixa.height > 0.5;
    };

    const aninhado = (elemento) => {
      let pai = elemento.parentElement;
      while (pai && pai !== raiz) {
        if (pai.matches('article, li')) return true;
        pai = pai.parentElement;
      }
      return false;
    };

    const somenteCabecalho = (elemento) => {
      const titulos = [...elemento.querySelectorAll('h1, h2, h3, h4, h5, h6')];
      if (titulos.length === 0) return false;
      if (elemento.querySelector(
        'a[href], button, input, select, textarea, img, time, ul, ol, p, span, div',
      )) return false;
      const corpo = String(elemento.innerText || '').replace(/\s+/g, ' ').trim();
      const cabecalho = titulos
        .map((titulo) => titulo.innerText)
        .join(' ')
        .replace(/\s+/g, ' ')
        .trim();
      return corpo === cabecalho;
    };

    const atributos = [
      'data-trilha', 'data-area', 'data-track', 'data-categoria',
      'data-filtro', 'data-filter', 'data-tipo',
    ];

    return [...raiz.querySelectorAll('article, li')]
      .filter((elemento) => (
        !aninhado(elemento) && !somenteCabecalho(elemento) && visivel(elemento)
      ))
      .map((elemento) => {
        let atributo = '';
        for (const nome of atributos) {
          const valor = elemento.getAttribute(nome);
          if (valor) {
            atributo = normalizar(valor);
            break;
          }
        }
        const rotulos = [...elemento.querySelectorAll(
          '[class*="track" i], [class*="trilha" i], [class*="tag" i], '
          + '[class*="badge" i], [class*="area" i], [class*="categoria" i], '
          + '[class*="type" i], [class*="tipo" i]',
        )]
          .map((rotulo) => normalizar(rotulo.innerText))
          .filter((texto) => Boolean(texto) && texto.length <= 60);

        const classeTrilha = (typeof elemento.className === 'string' ? elemento.className : '')
          .split(/\s+/)
          .filter((token) => /^(track|trilha|area|categoria|tema|eixo)[-_]/i.test(token))
          .map(normalizar)
          .join(' ');

        return {
          atributo,
          rotulos: rotulos.join(' '),
          classeTrilha,
          texto: normalizar(elemento.innerText),
        };
      });
  });
}

function cartaoPertence(cartao, alvo) {
  const alvos = [...new Set(
    [alvo.valor, alvo.texto].map(normalizarTrilha).filter(Boolean),
  )];
  if (cartao.atributo) return alvos.includes(cartao.atributo);
  const indicadores = [cartao.rotulos, cartao.classeTrilha].filter(Boolean);
  if (indicadores.length) {
    return alvos.some((valor) => (
      indicadores.some((indicador) => contemTrilha(indicador, valor))
    ));
  }
  return alvos.some((valor) => contemTrilha(cartao.texto, valor));
}

async function aguardarCartoesVisiveis(secao, condicao, limite = 1500) {
  const inicio = Date.now();
  let cartoes = await cartoesVisiveisDaSecao(secao);
  while (!condicao(cartoes) && Date.now() - inicio < limite) {
    await new Promise((resolver) => setTimeout(resolver, 50));
    cartoes = await cartoesVisiveisDaSecao(secao);
  }
  return cartoes;
}

function ehRotuloDeLimpar(texto) {
  const normalizado = normalizarTrilha(texto);
  return /^(todas|todos|all|limpar|mostrar todas|mostrar todos)\b/.test(normalizado);
}

async function trilhasDisponiveis(pagina) {
  const trilhas = await pagina.evaluate(() => {
    const limpar = (texto) => String(texto || '')
      .replace(/\s*\d+\s*$/, '')
      .replace(/\s+/g, ' ')
      .trim();
    const achadas = [];

    const seletores = document.querySelectorAll(
      'select[id*="filtro" i] option, select[id*="area" i] option, '
      + 'select[id*="trilha" i] option, select[name*="area" i] option, '
      + 'select[name*="trilha" i] option',
    );
    for (const opcao of seletores) {
      const texto = limpar(opcao.textContent);
      if (texto && !/todas|selecione|escolha/i.test(texto)) achadas.push(texto);
    }

    const botoes = document.querySelectorAll(
      '[role="group"] button, .filters button, .chip',
    );
    for (const botao of botoes) {
      const texto = limpar(botao.innerText);
      if (texto && !/todas|dia\s*\d|menu|\u2630/i.test(texto)) achadas.push(texto);
    }

    return [...new Set(achadas)];
  });
  return trilhas;
}

const PALAVRAS_IGNORADAS_TRILHA = new Set([
  'a', 'o', 'as', 'os', 'de', 'da', 'do', 'das', 'dos', 'e', 'em',
  'para', 'por', 'com', '&',
]);

// S03 reconhece a trilha por sinais de interface. O rotulo do filtro pode vir
// completo ("Inteligencia Artificial") e o cartao usar sigla ("IA"), palavra
// isolada ("Web") ou o rotulo inteiro; por isso cada trilha ganha chaves
// normalizadas, sem depender do texto exato do filtro.
function chavesDaTrilha(rotulo, todosNormalizados) {
  const norm = normalizarTrilha(rotulo);
  const palavras = norm
    .split(' ')
    .filter((palavra) => palavra.length >= 2 && !PALAVRAS_IGNORADAS_TRILHA.has(palavra));
  const outras = todosNormalizados.filter((outra) => outra !== norm);
  const unicas = palavras.filter((palavra) => !outras.some(
    (outra) => new RegExp(`(^| )${palavra}( |$)`).test(outra),
  ));
  const sigla = palavras.map((palavra) => palavra[0]).join('');
  const siglaLonga = palavras
    .filter((palavra) => palavra.length > 2)
    .map((palavra) => palavra[0])
    .join('');
  return {
    rotulo,
    norm,
    chaves: [...new Set([norm, sigla, siglaLonga, ...unicas])]
      .filter((chave) => chave && chave.length >= 2),
  };
}

async function analisarCartoesDaSecao(secao, trilhas) {
  return secao.evaluate((raiz, alvos) => {
    const normalizar = (texto) => String(texto || '')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, ' ')
      .trim();

    const contem = (texto, chaves) => {
      const alvo = ` ${texto} `;
      return chaves.some((chave) => alvo.includes(` ${chave} `));
    };

    const visivel = (elemento) => {
      if (elemento.hidden) return false;
      const estilo = getComputedStyle(elemento);
      if (
        estilo.display === 'none'
        || estilo.visibility === 'hidden'
        || estilo.visibility === 'collapse'
      ) return false;
      const caixa = elemento.getBoundingClientRect();
      return caixa.width > 0.5 && caixa.height > 0.5;
    };

    const aninhado = (elemento) => {
      let pai = elemento.parentElement;
      while (pai && pai !== raiz) {
        if (pai.matches('article, li')) return true;
        pai = pai.parentElement;
      }
      return false;
    };

    const somenteCabecalho = (elemento) => {
      const titulos = [...elemento.querySelectorAll('h1, h2, h3, h4, h5, h6')];
      if (titulos.length === 0) return false;
      if (elemento.querySelector(
        'a[href], button, input, select, textarea, img, time, ul, ol, p, span, div',
      )) return false;
      const corpo = String(elemento.innerText || '').replace(/\s+/g, ' ').trim();
      const cabecalho = titulos
        .map((titulo) => titulo.innerText)
        .join(' ')
        .replace(/\s+/g, ' ')
        .trim();
      return corpo === cabecalho;
    };

    const cartoes = [...raiz.querySelectorAll('article, li')]
      .filter((elemento) => (
        !aninhado(elemento) && !somenteCabecalho(elemento) && visivel(elemento)
      ));

    const textoCurto = (elemento) => String(elemento.innerText || '')
      .replace(/\s+/g, ' ')
      .trim();

    // Fonte alternativa de trilhas, usada somente quando o filtro enumera
    // menos de duas trilhas. O rotulo sai da interface visivel do proprio site
    // (texto, selo, classe, atributo ou legenda de cor), nunca de um valor
    // fixo do avaliador. Palavras que descrevem palestrante, horario, sala,
    // nivel ou dia nao viram trilha.
    const NAO_TRILHA = /^(palestrante|speaker|horario|sala|room|local|nivel|iniciante|intermediario|avancado|expert|basico|dia|day|data|duracao|duration|inscri|contato|gratuito|vagas|abertura|encerramento|intervalo|keynote|workshop|oficina|palestra|mesa|painel)\b/;
    const PREFIXO_TRILHA = /^(trilha|track|categoria|eixo|tema|segmento)\b\s*[:-]?\s*/i;
    const PREFIXO_AREA = /^area\b\s*[:-]\s*/i;
    const PREFIXO_TIPO = /^(keynote|workshop|oficina|palestra|mesa|painel)\b\s*[:-]?\s+/i;
    const TEM_PREFIXO = /^(trilha|track|categoria|eixo|tema|segmento|area|keynote|workshop|oficina|palestra|mesa|painel)\b/i;

    const limparCandidato = (bruto) => {
      let texto = String(bruto || '').replace(/\s+/g, ' ').trim();
      texto = texto.replace(/^[^\p{L}\p{N}]+/u, '').replace(/[^\p{L}\p{N})]+$/u, '').trim();
      if (!texto) return null;
      texto = texto
        .replace(PREFIXO_TRILHA, '')
        .replace(PREFIXO_AREA, '')
        .replace(PREFIXO_TIPO, '')
        .trim();
      texto = texto.replace(/\s+\d+\s*$/, '').trim();
      if (!texto || texto.length > 40) return null;
      const norm = normalizar(texto);
      if (!norm || norm.length < 2) return null;
      if (NAO_TRILHA.test(norm)) return null;
      if (/^\d/.test(norm)) return null;
      return texto;
    };

    // Legenda de cores fora dos cartoes: o texto curto do item de legenda
    // tambem nomeia a trilha. Sem ele um cartao identificado so por cor nao
    // teria rotulo para casar.
    const candidatosDeLegenda = new Set();
    for (const item of raiz.querySelectorAll('*')) {
      if (!visivel(item) || item.closest('article, li')) continue;
      const classe = typeof item.className === 'string' ? item.className : '';
      const normClasse = normalizar(classe);
      const atributos = normalizar([
        'data-trilha', 'data-area', 'data-track', 'data-categoria',
        'data-filtro', 'data-filter',
      ].map((nome) => item.getAttribute(nome) || '').join(' '));
      const pareceLegenda = /trilha|track|area|categoria|eixo|tema|legenda|legend|swatch/
        .test(normClasse) || Boolean(atributos);
      if (!pareceLegenda) continue;
      const aninhados = [...item.querySelectorAll('*')].some((filho) => {
        const classeFilho = typeof filho.className === 'string' ? filho.className : '';
        return /trilha|track|legenda|legend|swatch/.test(normalizar(classeFilho));
      });
      if (aninhados) continue;
      const texto = textoCurto(item);
      if (!texto || texto.length > 40) continue;
      const limpo = limparCandidato(texto);
      if (limpo) candidatosDeLegenda.add(limpo);
    }

    const marcador = (elemento) => {
      const classe = typeof elemento.className === 'string' ? elemento.className : '';
      const caixa = elemento.getBoundingClientRect();
      return /badge|tag|etiqueta|chip|rotulo|label|pill|dot|swatch|trilha|track|area|categoria|tipo|type|icon|icone|marca|selo/i
        .test(classe)
        || (caixa.width > 0 && caixa.width <= 36 && caixa.height > 0 && caixa.height <= 36)
        || elemento.getAttribute('role') === 'img';
    };

    const converterCor = (valor) => {
      const texto = String(valor || '');
      const achados = [];
      const padrao = /#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)/g;
      let achado;
      while ((achado = padrao.exec(texto)) !== null) {
        const bruto = achado[0];
        let r;
        let g;
        let b;
        let a = 1;
        if (bruto.startsWith('#')) {
          let hex = bruto.slice(1);
          if (hex.length === 3 || hex.length === 4) {
            hex = hex.split('').map((caractere) => caractere + caractere).join('');
          }
          if (hex.length !== 6 && hex.length !== 8) continue;
          r = parseInt(hex.slice(0, 2), 16);
          g = parseInt(hex.slice(2, 4), 16);
          b = parseInt(hex.slice(4, 6), 16);
          if (hex.length === 8) a = parseInt(hex.slice(6, 8), 16) / 255;
        } else {
          const partes = bruto
            .replace(/^rgba?\(/i, '')
            .replace(/\)$/, '')
            .split(/[,/\s]+/)
            .filter(Boolean);
          if (partes.length < 3) continue;
          r = Number(partes[0]);
          g = Number(partes[1]);
          b = Number(partes[2]);
          if (partes.length > 3) a = Number(partes[3]);
        }
        if (![r, g, b].every(Number.isFinite)) continue;
        if (!Number.isFinite(a) || a < 0.1) continue;
        const maior = Math.max(r, g, b);
        const menor = Math.min(r, g, b);
        if (maior - menor < 16) continue;
        if (menor > 238) continue;
        if (maior < 30) continue;
        achados.push(`${Math.round(r)},${Math.round(g)},${Math.round(b)}`);
      }
      return achados;
    };

    const coresDoElemento = (elemento, incluirFilhos) => {
      const cores = new Set();
      const coletar = (no) => {
        const estilo = getComputedStyle(no);
        const valores = [
          estilo.color,
          estilo.backgroundColor,
          estilo.borderTopColor,
          estilo.borderRightColor,
          estilo.borderBottomColor,
          estilo.borderLeftColor,
          estilo.outlineColor,
          estilo.boxShadow,
          estilo.backgroundImage,
          estilo.fill,
          estilo.stroke,
          estilo.getPropertyValue('--accent'),
          estilo.getPropertyValue('--cor'),
          estilo.getPropertyValue('--color'),
          estilo.getPropertyValue('--track-color'),
          estilo.getPropertyValue('--cor-trilha'),
        ];
        for (const valor of valores) {
          for (const cor of converterCor(valor)) cores.add(cor);
        }
      };
      coletar(elemento);
      if (incluirFilhos) {
        for (const filho of elemento.querySelectorAll('*')) {
          if (!visivel(filho) || !marcador(filho)) continue;
          coletar(filho);
        }
      }
      return cores;
    };

    // Legenda de cores: elementos visiveis fora dos cartoes que associam uma
    // trilha a uma cor. Cores usadas por mais de uma trilha sao descartadas
    // por nao identificarem a trilha.
    const donosDaCor = new Map();
    for (const elemento of raiz.querySelectorAll('*')) {
      if (!visivel(elemento) || elemento.closest('article, li')) continue;
      const texto = normalizar((elemento.innerText || '').replace(/\s*\d+\s*$/, ''));
      const atributos = normalizar([
        'data-trilha', 'data-area', 'data-track', 'data-categoria',
        'data-filtro', 'data-filter', 'title', 'aria-label',
      ].map((nome) => elemento.getAttribute(nome) || '').join(' '));
      const casam = alvos.filter((alvo) => {
        const porTexto = Boolean(texto)
          && (texto === alvo.norm || alvo.chaves.includes(texto));
        const porAtributo = Boolean(atributos)
          && alvo.chaves.some((chave) => contem(atributos, [chave]));
        return porTexto || porAtributo;
      });
      const unicas = [...new Set(casam.map((alvo) => alvo.norm))];
      if (unicas.length !== 1) continue;
      for (const cor of coresDoElemento(elemento, true)) {
        if (!donosDaCor.has(cor)) donosDaCor.set(cor, new Set());
        donosDaCor.get(cor).add(unicas[0]);
      }
    }
    const coresPorTrilha = new Map();
    for (const [cor, donos] of donosDaCor) {
      if (donos.size !== 1) continue;
      const dono = [...donos][0];
      if (!coresPorTrilha.has(dono)) coresPorTrilha.set(dono, new Set());
      coresPorTrilha.get(dono).add(cor);
    }

    const analisados = cartoes.map((elemento, indice) => {
      const nomesDeAtributo = [
        'data-trilha', 'data-area', 'data-track', 'data-categoria',
        'data-filtro', 'data-filter', 'data-tipo', 'title', 'aria-label',
      ];
      const atributos = normalizar([
        ...nomesDeAtributo.map((nome) => elemento.getAttribute(nome) || ''),
        typeof elemento.className === 'string' ? elemento.className : '',
      ].join(' '));

      const textos = new Set();
      const rotuloDeTrilha = (elemento) => /badge|tag|etiqueta|chip|rotulo|label|pill|trilha|track|area|categoria|tipo|type|selo|marca/i
        .test(typeof elemento.className === 'string' ? elemento.className : '');
      const textoDescritivo = (elemento) => /titulo|title|descri|resumo|summary|bio|sinopse|meta|speaker|palestrante|horario|time|room|local|sala/i
        .test(typeof elemento.className === 'string' ? elemento.className : '');
      for (const no of elemento.childNodes) {
        if (no.nodeType !== 3) continue;
        const texto = String(no.textContent || '').trim();
        if (texto && texto.length <= 60) textos.add({ texto: normalizar(texto), rotulo: false });
      }
      for (const filho of elemento.querySelectorAll('*')) {
        if (!visivel(filho)) continue;
        if (filho.matches('h1, h2, h3, h4, h5, h6')) continue;
        if (textoDescritivo(filho)) continue;
        const texto = String(filho.innerText || '').trim();
        if (!texto || texto.length > 60) continue;
        textos.add({ texto: normalizar(texto), rotulo: rotuloDeTrilha(filho) });
      }
      const textoDoCartao = normalizar(elemento.innerText || '');

      const candidatos = new Set();
      const registrarCandidato = (bruto) => {
        const limpo = limparCandidato(bruto);
        if (limpo) candidatos.add(limpo);
      };
      for (const no of elemento.childNodes) {
        if (no.nodeType !== 3) continue;
        const texto = String(no.textContent || '').trim();
        if (texto && TEM_PREFIXO.test(normalizar(texto))) registrarCandidato(texto);
      }
      for (const filho of elemento.querySelectorAll('*')) {
        if (!visivel(filho)) continue;
        if (filho.matches('h1, h2, h3, h4, h5, h6')) continue;
        if (textoDescritivo(filho)) continue;
        const texto = String(filho.innerText || '').trim();
        if (!texto || texto.length > 60) continue;
        const classe = typeof filho.className === 'string' ? filho.className : '';
        const normClasse = normalizar(classe);
        const normTexto = normalizar(texto);
        const nomeado = normalizar([
          'data-trilha', 'data-area', 'data-track', 'data-categoria',
          'data-filtro', 'data-filter',
        ].map((nome) => filho.getAttribute(nome) || '').concat([
          filho.getAttribute('aria-label') || '',
          filho.getAttribute('title') || '',
        ]).join(' '));
        const especifico = /trilha|track|area|categoria|eixo|tema|segmento/.test(normClasse);
        const tipo = /tipo|type/.test(normClasse);
        const generico = /badge|tag|chip|pill|selo|etiqueta|rotulo|label|marca|dot|swatch/.test(normClasse);
        const temPrefixo = TEM_PREFIXO.test(normTexto);
        const maiusculo = /\p{L}/u.test(texto)
          && texto === texto.toUpperCase()
          && texto.length <= 20;
        const corroborado = Boolean(nomeado) || normTexto
          .split(' ')
          .some((palavra) => (
            palavra.length >= 2 && normClasse.split(' ').includes(palavra)
          ));
        if (especifico || tipo || temPrefixo || (generico && (corroborado || maiusculo))) {
          registrarCandidato(texto);
        }
      }

      const selos = new Set();
      for (const filho of elemento.querySelectorAll('*')) {
        if (!visivel(filho) || !marcador(filho)) continue;
        const partes = [
          filho.innerText || '',
          filho.getAttribute('title') || '',
          filho.getAttribute('aria-label') || '',
          filho.getAttribute('data-trilha') || '',
          filho.getAttribute('data-area') || '',
          filho.getAttribute('data-track') || '',
          typeof filho.className === 'string' ? filho.className : '',
        ];
        const texto = normalizar(partes.join(' '));
        if (texto) selos.add(texto);
      }

      const cores = coresDoElemento(elemento, true);
      const casadas = new Map();
      const registrar = (alvo, sinal) => {
        if (!casadas.has(alvo.norm)) {
          casadas.set(alvo.norm, { rotulo: alvo.rotulo, sinais: new Set() });
        }
        casadas.get(alvo.norm).sinais.add(sinal);
      };
      for (const alvo of alvos) {
        const porTexto = [...textos].some((item) => (
          item.rotulo ? contem(item.texto, alvo.chaves) : alvo.chaves.includes(item.texto)
        ));
        const porSelo = [...selos].some((texto) => contem(texto, alvo.chaves));
        const porCor = [...(coresPorTrilha.get(alvo.norm) || [])]
          .some((cor) => cores.has(cor));
        const porAtributo = Boolean(atributos) && contem(atributos, alvo.chaves);
        if (porTexto) registrar(alvo, 'texto');
        if (porSelo) registrar(alvo, 'selo');
        if (porCor) registrar(alvo, 'cor');
        if (porAtributo && (porSelo || porCor)) registrar(alvo, 'atributo');
      }

      const titulo = (
        elemento.querySelector('h1, h2, h3, h4, h5, h6')?.innerText
        || textoDoCartao
        || ''
      ).trim();
      return {
        indice: indice + 1,
        chave: normalizar(titulo).slice(0, 120) || `cartao ${indice + 1}`,
        texto: textoDoCartao.slice(0, 160),
        trilhas: [...casadas.values()].map((item) => ({
          rotulo: item.rotulo,
          sinais: [...item.sinais],
        })),
        candidatos: [...candidatos],
      };
    });

    return {
      cartoes: analisados,
      candidatos: [...new Set([
        ...candidatosDeLegenda,
        ...analisados.flatMap((cartao) => cartao.candidatos),
      ])],
    };
  }, trilhas);
}

async function indicesControlesDeDia(secao) {
  const candidatos = secao.locator('[data-day], [role="tab"], button');
  const total = await candidatos.count();
  const indices = [];
  for (let indice = 0; indice < total; indice += 1) {
    const candidato = candidatos.nth(indice);
    if (!(await candidato.isVisible().catch(() => false))) continue;
    const info = await candidato.evaluate((elemento) => ({
      texto: String(elemento.innerText || '').trim(),
      dataDay: elemento.getAttribute('data-day'),
      role: elemento.getAttribute('role'),
    })).catch(() => null);
    if (!info) continue;
    const texto = normalizarTrilha(info.texto);
    const ehDia = info.dataDay !== null
      || info.role === 'tab'
      || /^(dia|day)\s*\d+\b/.test(texto)
      || /^(seg|ter|qua|qui|sex|sab|dom)\b/.test(texto)
      || /\b\d{1,2}\s*(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\b/.test(texto)
      || /\b\d{1,2}\s*\/\s*\d{1,2}\b/.test(texto);
    if (ehDia) indices.push(indice);
  }
  return indices;
}

// Conta a programacao completa. Quando a interface separa dias em abas ou
// paginas, cada visao e acionada e os cartoes sao unidos pela chave visivel
// (titulo). Assim um app com 6 palestras por dia e 2 dias nao passa por 6.
// Os rotulos candidatos tambem sao unidos entre as visoes, para que uma trilha
// que so aparece em outro dia possa namear a fonte alternativa de trilhas.
async function coletarProgramacao(pagina, secao, trilhas) {
  const seletor = '[data-day], [role="tab"], button';
  const inicial = await analisarCartoesDaSecao(secao, trilhas);
  const candidatos = new Set(inicial.candidatos);
  const indices = await indicesControlesDeDia(secao);
  if (indices.length < 2) {
    return {
      cartoes: inicial.cartoes,
      visaoInicial: inicial.cartoes.length,
      dias: 1,
      candidatos: [...candidatos],
    };
  }

  const unicos = new Map();
  for (const indice of indices) {
    const controle = secao.locator(seletor).nth(indice);
    try {
      await controle.click({ timeout: 1500 });
      await pagina.waitForTimeout(80);
    } catch {
      // A visao atual continua sendo considerada; a uniao evita duplicar.
    }
    const analise = await analisarCartoesDaSecao(secao, trilhas);
    for (const candidato of analise.candidatos) candidatos.add(candidato);
    for (const cartao of analise.cartoes) {
      if (!unicos.has(cartao.chave)) unicos.set(cartao.chave, cartao);
    }
  }
  return {
    cartoes: [...unicos.values()],
    visaoInicial: inicial.cartoes.length,
    dias: indices.length,
    candidatos: [...candidatos],
  };
}

async function localizarFormulario(pagina) {
  const porId = pagina.locator('#form-inscricao');
  if (await porId.count()) return porId.first();

  const porEmail = pagina
    .locator('form')
    .filter({ has: pagina.locator('input[type="email"], input[name*="mail" i]') })
    .first();
  if (await porEmail.count()) return porEmail;

  throw new FalhaCriterio('formulario de inscricao nao encontrado');
}

async function acionarMarcador(marcador) {
  if (await marcador.isChecked()) return;

  // O controle pode estar visualmente oculto e coberto pela marca desenhada ao
  // lado. O caminho preferencial e o clique no rotulo ou na marca visivel; o
  // input so entra como fallback quando e visivel e acionavel, nunca com force.
  const marca = marcador.locator(
    'xpath=following-sibling::*[1][contains(concat(" ", normalize-space(@class), " "), " custom-check ")]',
  );
  const rotulo = marcador.locator('xpath=ancestor::label[1]');
  const alvos = [];
  if (await marca.count() && await marca.first().isVisible()) alvos.push(marca.first());
  if (await rotulo.count() && await rotulo.first().isVisible()) alvos.push(rotulo.first());
  alvos.push(marcador);

  let ultimoErro;
  for (const alvo of alvos) {
    try {
      await alvo.click({ timeout: 5000 });
    } catch (erro) {
      ultimoErro = erro;
      continue;
    }
    if (await marcador.isChecked()) return;
  }

  throw ultimoErro || new FalhaCriterio('marcador obrigatorio nao ficou marcado apos o clique');
}

// Rotulos e nomes que identificam o campo de assunto/palestra/area. Em S07
// esse e o campo deixado vazio para observar a rejeicao de "palestra nao
// selecionada"; em S06 ele tambem precisa ser preenchido.
const CAMPO_ASSUNTO = /palestra|trilha|[aá]rea|interesse|atividade|tema|talk|session|assunto/i;
const CAMPO_DIA = /\bdia\b|\bday\b|\bdata\b|\bdate\b/i;
const CAMPO_CONSENTIMENTO = /termo|aceite|consent|concord|autoriz|comunicac|newsletter|privacidade/i;

async function rotuloDoCampo(campo) {
  return campo.evaluate((elemento) => {
    const partes = [
      elemento.getAttribute('name') || '',
      elemento.id || '',
      elemento.getAttribute('aria-label') || '',
      elemento.getAttribute('placeholder') || '',
    ];
    if (elemento.id) {
      const rotulo = document.querySelector(`label[for="${CSS.escape(elemento.id)}"]`);
      if (rotulo) partes.push(rotulo.textContent || '');
    }
    const paiRotulo = elemento.closest('label');
    if (paiRotulo) partes.push(paiRotulo.textContent || '');
    const grupo = elemento.closest('fieldset');
    if (grupo) partes.push(grupo.querySelector('legend')?.textContent || '');
    return partes.join(' ').replace(/\s+/g, ' ').trim();
  });
}

function valorParaEntrada(tipo, rotulo) {
  if (tipo === 'email') return 'participante@example.com';
  if (tipo === 'tel' || /telefone|phone|celular|whatsapp/i.test(rotulo)) return '(11) 91234-5678';
  if (tipo === 'number') return '10';
  if (tipo === 'date') return '2026-10-15';
  if (tipo === 'url') return 'https://example.com';
  if (/institui|empresa|organiza|escola|school|company/i.test(rotulo)) return 'Instituto Federal';
  return 'Participante Exemplo';
}

async function limparSelecao(seletor) {
  if ((await seletor.inputValue()) === '') return;
  try {
    await seletor.selectOption('', { timeout: 1000 });
  } catch {
    // Alguns formularios desabilitam a opcao vazia; limpar pelo DOM e a
    // interacao equivalente para observarmos o caso "sem selecao".
    await seletor.evaluate((elemento) => {
      elemento.value = '';
      elemento.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }
}

async function preencherCampos(formulario, { nome, email, palestra }) {
  const campoNome = formulario
    .locator('input[name="nome" i], input[name="name" i], input[type="text"]')
    .first();
  exigir(await campoNome.count() > 0, 'campo de nome nao encontrado');
  await campoNome.fill(nome);

  const campoEmail = formulario
    .locator('input[type="email"], input[name*="mail" i]')
    .first();
  exigir(await campoEmail.count() > 0, 'campo de e-mail nao encontrado');
  await campoEmail.fill(email);

  // Preenche tambem os demais campos de texto vazios (telefone, instituicao,
  // empresa etc.). Alguns apps validam esses campos mesmo sem `required`.
  const entradas = formulario.locator('input');
  for (let i = 0; i < await entradas.count(); i += 1) {
    const entrada = entradas.nth(i);
    const tipo = ((await entrada.getAttribute('type')) || 'text').toLowerCase();
    if (['hidden', 'checkbox', 'radio', 'submit', 'button', 'reset', 'file', 'image', 'color', 'range']
      .includes(tipo)) continue;
    if (!(await entrada.isVisible())) continue;
    if ((await entrada.inputValue()) !== '') continue;
    const rotulo = await rotuloDoCampo(entrada);
    await entrada.fill(valorParaEntrada(tipo, rotulo));
  }

  // Preenche todos os selects visiveis, nao apenas o primeiro. Com
  // `palestra === null` (caso de S07), apenas o select de assunto fica vazio.
  const seletores = formulario.locator('select');
  const totalSeletores = await seletores.count();
  let assuntoPulado = false;
  for (let i = 0; i < totalSeletores; i += 1) {
    const seletor = seletores.nth(i);
    if (!(await seletor.isVisible())) continue;

    const opcoes = await seletor.locator('option').evaluateAll((itens) =>
      itens
        .map((item) => ({ valor: item.value, texto: item.textContent.trim() }))
        .filter((item) => item.valor !== ''),
    );
    const rotulo = await rotuloDoCampo(seletor);
    const ehAssunto = CAMPO_ASSUNTO.test(rotulo)
      || (totalSeletores === 1 && !CAMPO_DIA.test(rotulo));

    if (palestra === null && ehAssunto && !assuntoPulado) {
      await limparSelecao(seletor);
      assuntoPulado = true;
      continue;
    }
    if (opcoes.length === 0) continue;

    let escolhida = null;
    if (palestra && palestra !== '__primeira__') {
      escolhida = opcoes.find((item) => item.valor === palestra || item.texto === palestra) || null;
    }
    if (!escolhida) escolhida = opcoes[0];
    await seletor.selectOption(escolhida.valor);
  }

  const areas = formulario.locator('textarea');
  for (let i = 0; i < await areas.count(); i += 1) {
    const area = areas.nth(i);
    if (await area.isVisible() && (await area.inputValue()) === '') {
      await area.fill('Participação confirmada.');
    }
  }

  // Radios: escolhe a primeira opcao de cada grupo. Com `palestra === null`,
  // deixa sem marcacao o grupo de assunto.
  const radios = formulario.locator('input[type="radio"]');
  const gruposVistos = new Set();
  for (let i = 0; i < await radios.count(); i += 1) {
    const radio = radios.nth(i);
    if (!(await radio.isVisible())) continue;
    const grupo = (await radio.getAttribute('name')) || `__radio_${i}`;
    if (gruposVistos.has(grupo)) continue;
    gruposVistos.add(grupo);

    let marcador = null;
    const doGrupo = formulario.locator(`input[type="radio"][name="${grupo}"]`);
    for (let j = 0; j < await doGrupo.count(); j += 1) {
      const candidato = doGrupo.nth(j);
      if (await candidato.isVisible() && !(await candidato.isChecked())) {
        marcador = candidato;
        break;
      }
    }
    if (!marcador) continue;

    const rotulo = await rotuloDoCampo(marcador);
    if (palestra === null && CAMPO_ASSUNTO.test(rotulo) && !assuntoPulado) {
      assuntoPulado = true;
      continue;
    }
    await acionarMarcador(marcador);
  }

  // Checkbox: cobre os obrigatorios, os de consentimento e os grupos de area.
  const checkboxes = formulario.locator('input[type="checkbox"]');
  const gruposCaixa = new Map();
  for (let i = 0; i < await checkboxes.count(); i += 1) {
    const caixa = checkboxes.nth(i);
    const nomeCaixa = (await caixa.getAttribute('name')) || `__check_${i}`;
    if (!gruposCaixa.has(nomeCaixa)) gruposCaixa.set(nomeCaixa, []);
    gruposCaixa.get(nomeCaixa).push(caixa);
  }

  for (const [nomeCaixa, grupo] of gruposCaixa) {
    const marcados = [];
    for (const caixa of grupo) {
      if (await caixa.isChecked()) marcados.push(caixa);
    }
    if (marcados.length > 0) continue;

    const primeiro = grupo[0];
    const rotulo = await rotuloDoCampo(primeiro);
    const obrigatorio = await primeiro.getAttribute('required') !== null
      || await primeiro.evaluate((elemento) => elemento.required);
    const consentimento = CAMPO_CONSENTIMENTO.test(rotulo);
    const assunto = CAMPO_ASSUNTO.test(rotulo) || CAMPO_ASSUNTO.test(nomeCaixa);
    const dia = CAMPO_DIA.test(rotulo) || CAMPO_DIA.test(nomeCaixa);
    // Muitos formularios marcam o campo como obrigatorio apenas no texto
    // (asterisco/legenda) e nao no atributo `required`.
    const indicadoObrigatorio = /\*/.test(rotulo) || /obrigat[oó]ri|required/i.test(rotulo);

    if (palestra === null && assunto && !assuntoPulado) {
      assuntoPulado = true;
      continue;
    }
    if (!obrigatorio && !consentimento && !assunto && !dia && !indicadoObrigatorio) continue;

    let alvo = null;
    for (const caixa of grupo) {
      const pai = caixa.locator('xpath=ancestor::label[1]');
      if (await pai.count() && await pai.first().isVisible()) {
        alvo = caixa;
        break;
      }
      if (await caixa.isVisible()) {
        alvo = caixa;
        break;
      }
    }
    if (alvo) await acionarMarcador(alvo);
  }
}

async function enviar(pagina, formulario) {
  const botao = formulario
    .locator('button[type="submit"], input[type="submit"], button:not([type])')
    .first();
  exigir(await botao.count() > 0, 'botao de envio nao encontrado');
  await botao.click();
  await pagina.waitForTimeout(150);
}

// Depois de uma inscricao o app pode ocultar o formulario e exibir um controle
// para abri-lo de novo. O caminho real de usuario e esse controle; nunca
// alteramos `hidden` por JavaScript nem usamos `force`.
const TEXTO_NOVA_INSCRICAO = /fazer\s+outra\s+inscri[cç][aã]o|nova\s+inscri[cç][aã]o/i;

async function localizarControleNovaInscricao(pagina) {
  const porId = pagina.locator('#newRegBtn');
  if (await porId.count()) {
    const controle = porId.first();
    if (await controle.isVisible()) return controle;
  }

  const candidatos = pagina.locator('button, a, [role="button"]');
  const total = await candidatos.count();
  for (let i = 0; i < total; i += 1) {
    const controle = candidatos.nth(i);
    if (!(await controle.isVisible())) continue;
    const texto = (await controle.innerText()).replace(/\s+/g, ' ').trim();
    if (TEXTO_NOVA_INSCRICAO.test(texto)) return controle;
  }

  return null;
}

async function garantirFormularioVisivel(pagina, formulario) {
  if (await formulario.isVisible()) return formulario;

  const controle = await localizarControleNovaInscricao(pagina);
  exigir(controle, 'formulario oculto apos a inscricao e sem controle visivel para abri-lo');

  try {
    await controle.click({ timeout: 5000 });
  } catch (erro) {
    throw new FalhaCriterio(`nao foi possivel abrir o formulario oculto: ${erro.message}`);
  }

  try {
    await formulario.waitFor({ state: 'visible', timeout: 5000 });
  } catch {
    throw new FalhaCriterio('formulario continuou oculto apos acionar "fazer outra inscricao"');
  }

  return formulario;
}

// Preenche os controles obrigatorios que nao sao nome/e-mail: todos os selects
// vazios, os marcadores obrigatorios e ao menos um item de cada grupo de caixas
// dentro de um fieldset. Roda apenas no caminho de inscricao valida, para que
// S07 continue observando os casos invalidos campo a campo.
async function completarCamposObrigatorios(formulario, email) {
  const selects = formulario.locator('select');
  for (let i = 0; i < await selects.count(); i += 1) {
    const seletor = selects.nth(i);
    if (!(await seletor.isVisible()) || (await seletor.inputValue()) !== '') continue;
    const opcoes = await seletor.locator('option').evaluateAll((itens) =>
      itens
        .filter((item) => item.value !== '' && !item.disabled)
        .map((item) => item.value));
    if (opcoes.length) await seletor.selectOption(opcoes[0]);
  }

  // Campos de texto vazios alem de nome e e-mail (instituicao, telefone,
  // cidade, cargo) precisam de um valor plausivel para a inscricao ser aceita.
  // Alguns formularios exigem esses campos no JavaScript sem usar `required`,
  // por isso a varredura inclui todos os campos visiveis.
  const textos = formulario.locator('input, textarea');
  for (let i = 0; i < await textos.count(); i += 1) {
    const campo = textos.nth(i);
    const tipo = (await campo.getAttribute('type') || 'text').toLowerCase();
    if (['hidden', 'checkbox', 'radio', 'password'].includes(tipo)) continue;
    if (['file', 'submit', 'button', 'reset', 'image'].includes(tipo)) continue;
    if (await campo.isDisabled() || (await campo.getAttribute('readonly')) !== null) continue;
    if (!(await campo.isVisible()) || (await campo.inputValue()) !== '') continue;
    const identificacao = [
      await campo.getAttribute('name'),
      await campo.getAttribute('id'),
      await campo.getAttribute('placeholder'),
      await campo.getAttribute('aria-label'),
    ].filter(Boolean).join(' ').toLowerCase();
    let valor = 'Participante';
    if (tipo === 'email' || /e-?mail/.test(identificacao)) valor = email;
    else if (/telefone|phone|celular|whats/.test(identificacao)) valor = '(11) 99999-9999';
    else if (/nome|name/.test(identificacao)) valor = 'Ana Souza';
    else if (/institu|empresa|organiz|escola|universidade|faculdade/.test(identificacao)) {
      valor = 'Instituto Federal';
    } else if (/cargo|profiss|ocupacao/.test(identificacao)) valor = 'Estudante';
    else if (/cidade|city/.test(identificacao)) valor = 'Sao Paulo';
    else if (tipo === 'number') valor = '20';
    await campo.fill(valor);
  }

  const acionavel = async (marcador) => {
    if (await marcador.isVisible()) return true;
    const rotulo = marcador.locator('xpath=ancestor::label[1]');
    return (await rotulo.count()) > 0 && rotulo.first().isVisible();
  };

  const fieldsets = formulario.locator('fieldset');
  for (let i = 0; i < await fieldsets.count(); i += 1) {
    const grupo = fieldsets.nth(i);
    if (!(await grupo.isVisible())) continue;
    const marcadores = grupo.locator('input[type="checkbox"], input[type="radio"]');
    const total = await marcadores.count();
    if (total === 0) continue;
    let algumMarcado = false;
    for (let j = 0; j < total; j += 1) {
      if (await marcadores.nth(j).isChecked()) {
        algumMarcado = true;
        break;
      }
    }
    if (algumMarcado) continue;
    for (let j = 0; j < total; j += 1) {
      const marcador = marcadores.nth(j);
      if (await acionavel(marcador)) {
        await acionarMarcador(marcador);
        break;
      }
    }
  }

  const obrigatorios = formulario.locator(
    'input[type="checkbox"][required], input[type="radio"][required]',
  );
  for (let i = 0; i < await obrigatorios.count(); i += 1) {
    const marcador = obrigatorios.nth(i);
    if (await acionavel(marcador) && !(await marcador.isChecked())) {
      await acionarMarcador(marcador);
    }
  }

  // Alguns formularios validam o aceite dos termos no JavaScript sem marcar o
  // input como required. O texto do rotulo/nome identifica esses consentimentos.
  const consentimentos = formulario.locator('input[type="checkbox"]');
  for (let i = 0; i < await consentimentos.count(); i += 1) {
    const marcador = consentimentos.nth(i);
    if (!(await acionavel(marcador)) || (await marcador.isChecked())) continue;
    const rotulo = marcador.locator('xpath=ancestor::label[1]');
    const textoRotulo = (await rotulo.count()) ? await rotulo.first().innerText() : '';
    const identificacao = [
      await marcador.getAttribute('name'),
      await marcador.getAttribute('id'),
      await marcador.getAttribute('value'),
      await marcador.getAttribute('aria-label'),
      textoRotulo,
    ].filter(Boolean).join(' ').toLowerCase();
    if (/termo|aceite|aceito|concordo|consent|privacidade|comunica/.test(identificacao)) {
      await acionarMarcador(marcador);
    }
  }
}

async function preencherInscricaoValida(pagina, dados = {}) {
  const nome = dados.nome || 'Ana Souza';
  const email = dados.email || 'ana.souza@example.com';
  const formulario = await garantirFormularioVisivel(pagina, await localizarFormulario(pagina));
  await preencherCampos(formulario, {
    nome,
    email,
    palestra: dados.palestra === null ? null : (dados.palestra || '__primeira__'),
  });
  if (dados.palestra !== null) await completarCamposObrigatorios(formulario);
  await enviar(pagina, formulario);
  return { nome, email };
}

// S07 exige um controle proprio de palestra/atividade. Area, perfil e dia tem
// seletores e mensagens proprios: nao podem ser confundidos com a palestra.
const TERMO_PALESTRA = /\bpalestras?\b|\batividades?\b|\btalks?\b/i;
const MENSAGEM_OUTRO_CAMPO = /área|\barea\b|perfil|\bdias?\b/i;

function descreverCampo(el) {
  const limpar = (valor) => String(valor || '').replace(/\s+/g, ' ').trim();
  const rotulos = el.labels ? [...el.labels].map((rotulo) => rotulo.innerText) : [];
  const conjunto = el.closest('fieldset, [role="radiogroup"], [role="group"]');
  const legenda = conjunto
    ? limpar(conjunto.querySelector('legend')?.innerText || conjunto.getAttribute('aria-label') || '')
    : '';
  const referenciados = (el.getAttribute('aria-labelledby') || '')
    .split(/\s+/)
    .filter(Boolean)
    .map((id) => document.getElementById(id)?.innerText || '');
  let anterior = el.previousElementSibling;
  while (anterior && !limpar(anterior.innerText)) anterior = anterior.previousElementSibling;
  const caixa = el.closest('.field, .campo, .form-field, .input-group, .form-group');
  const proprio = el.tagName === 'SELECT' ? el.innerText : '';
  const contexto = limpar([
    el.id,
    el.getAttribute('name'),
    el.getAttribute('aria-label'),
    el.getAttribute('placeholder'),
    ...rotulos,
    legenda,
    ...referenciados,
    anterior ? anterior.innerText : '',
    caixa ? caixa.innerText : '',
    proprio,
  ].join(' '));
  const estilo = getComputedStyle(el);
  const tamanho = el.getBoundingClientRect();
  return {
    id: el.id || '',
    nome: el.getAttribute('name') || '',
    tipo: (el.getAttribute('type') || el.tagName || '').toLowerCase(),
    valor: String(el.value || ''),
    marcado: Boolean(el.checked),
    multiplo: Boolean(el.multiple),
    visivel:
      !el.hidden
      && estilo.display !== 'none'
      && estilo.visibility !== 'hidden'
      && tamanho.width > 0
      && tamanho.height > 0,
    obrigatorio:
      Boolean(el.required)
      || el.getAttribute('aria-required') === 'true'
      || (conjunto ? conjunto.getAttribute('aria-required') === 'true' : false),
    rotulo: limpar([...rotulos, legenda].join(' ')),
    contexto: contexto.slice(0, 400),
  };
}

async function localizarControlePalestra(formulario) {
  const selects = formulario.locator('select');
  const totalSelects = await selects.count();
  for (let i = 0; i < totalSelects; i += 1) {
    const info = await selects.nth(i).evaluate(descreverCampo);
    if (!TERMO_PALESTRA.test(info.contexto)) continue;
    return {
      tipo: 'select',
      indice: i,
      locator: selects.nth(i),
      obrigatorio: info.obrigatorio,
      descricao: info.rotulo || 'palestra',
    };
  }

  const marcadores = formulario.locator('input[type="radio"], input[type="checkbox"]');
  const totalMarcadores = await marcadores.count();
  const grupos = new Map();
  for (let i = 0; i < totalMarcadores; i += 1) {
    const info = await marcadores.nth(i).evaluate(descreverCampo);
    const chave = info.nome ? `nome:${info.nome}` : `indice:${i}`;
    if (!grupos.has(chave)) {
      grupos.set(chave, { indices: [], info, obrigatorio: false, chaves: new Set() });
    }
    const grupo = grupos.get(chave);
    grupo.indices.push(i);
    grupo.chaves.add(`${info.nome}::${info.id}`);
    if (info.obrigatorio) grupo.obrigatorio = true;
  }
  for (const grupo of grupos.values()) {
    if (!TERMO_PALESTRA.test(grupo.info.contexto)) continue;
    return {
      tipo: 'marcadores',
      indices: grupo.indices,
      marcadores,
      chaves: grupo.chaves,
      obrigatorio: grupo.obrigatorio,
      descricao: grupo.info.rotulo || 'palestra',
    };
  }

  return null;
}

async function selecionarPrimeiraOpcao(seletor) {
  const opcoes = await seletor.locator('option').evaluateAll((itens) =>
    itens
      .map((item) => ({ valor: item.value, desabilitada: item.disabled }))
      .filter((item) => item.valor !== '' && !item.desabilitada));
  if (opcoes.length === 0) return null;
  await seletor.selectOption(opcoes[0].valor);
  return opcoes[0].valor;
}

async function limparSelect(seletor) {
  const multiplo = await seletor.evaluate((el) => Boolean(el.multiple));
  if (multiplo) {
    await seletor.selectOption([]);
    return;
  }
  try {
    await seletor.selectOption('', { timeout: 1000 });
  } catch {
    await seletor.evaluate((el) => {
      el.value = '';
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }
}

async function definirPalestra(controle, selecionar) {
  if (controle.tipo === 'select') {
    if (selecionar) {
      const valor = await selecionarPrimeiraOpcao(controle.locator);
      exigir(valor !== null, 'controle de palestra ou atividade sem opcao selecionavel');
    } else {
      await limparSelect(controle.locator);
    }
    return;
  }

  if (selecionar) {
    for (const indice of controle.indices) {
      const marcador = controle.marcadores.nth(indice);
      if (!(await marcador.isChecked())) {
        await acionarMarcador(marcador);
        return;
      }
    }
    return;
  }

  for (const indice of controle.indices) {
    const marcador = controle.marcadores.nth(indice);
    if (!(await marcador.isChecked())) continue;
    if ((await marcador.getAttribute('type')) === 'radio') {
      await marcador.evaluate((el) => {
        el.checked = false;
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      });
    } else {
      await marcador.uncheck().catch(async () => {
        await marcador.evaluate((el) => {
          el.checked = false;
          el.dispatchEvent(new Event('input', { bubbles: true }));
          el.dispatchEvent(new Event('change', { bubbles: true }));
        });
      });
    }
  }
}

async function palestraVazia(controle) {
  if (controle.tipo === 'select') return (await controle.locator.inputValue()) === '';
  for (const indice of controle.indices) {
    if (await controle.marcadores.nth(indice).isChecked()) return false;
  }
  return true;
}

function valorParaTipo(tipo) {
  switch (tipo) {
    case 'email': return 'ana.souza@example.com';
    case 'tel': return '(11) 99999-9999';
    case 'url': return 'https://example.com';
    case 'number': return '1';
    case 'date': return '2026-11-27';
    case 'password': return 'Senha123!';
    default: return 'Ana Souza';
  }
}

async function preencherDemaisCampos(formulario, controle, { nome, email }) {
  const campoNome = formulario
    .locator('input[name="nome" i], input[name="name" i], input[type="text"]')
    .first();
  exigir(await campoNome.count() > 0, 'campo de nome nao encontrado');
  await campoNome.fill(nome);

  const campoEmail = formulario
    .locator('input[type="email"], input[name*="mail" i]')
    .first();
  exigir(await campoEmail.count() > 0, 'campo de e-mail nao encontrado');
  await campoEmail.fill(email);

  const selects = formulario.locator('select');
  for (let i = 0; i < await selects.count(); i += 1) {
    if (controle.tipo === 'select' && controle.indice === i) continue;
    if ((await selects.nth(i).inputValue()) === '') {
      await selecionarPrimeiraOpcao(selects.nth(i));
    }
  }

  const areas = formulario.locator('textarea');
  for (let i = 0; i < await areas.count(); i += 1) {
    const area = areas.nth(i);
    if ((await area.isVisible()) && (await area.inputValue()) === '') {
      await area.fill('Participação confirmada.');
    }
  }

  const entradas = formulario.locator('input');
  const ignorados = new Set(['checkbox', 'radio', 'hidden', 'submit', 'button', 'reset', 'file', 'image']);
  for (let i = 0; i < await entradas.count(); i += 1) {
    const entrada = entradas.nth(i);
    const info = await entrada.evaluate(descreverCampo);
    if (ignorados.has(info.tipo)) continue;
    if (!info.obrigatorio || !info.visivel || info.valor !== '') continue;
    await entrada.fill(valorParaTipo(info.tipo));
  }

  const marcadores = formulario.locator('input[type="radio"], input[type="checkbox"]');
  for (let i = 0; i < await marcadores.count(); i += 1) {
    const marcador = marcadores.nth(i);
    const info = await marcador.evaluate(descreverCampo);
    if (!info.obrigatorio || !info.visivel || info.marcado) continue;
    if (controle.tipo === 'marcadores' && controle.chaves.has(`${info.nome}::${info.id}`)) continue;
    await acionarMarcador(marcador);
  }
}

async function prepararCasoPalestra(formulario, controle, dados) {
  await preencherDemaisCampos(formulario, controle, dados);
  await definirPalestra(controle, Boolean(dados.palestra));
  if (!dados.palestra) {
    exigir(await palestraVazia(controle), 'nao foi possivel deixar a palestra vazia');
  }
}

async function mensagensDeErro(pagina) {
  const locator = pagina.locator(
    '#erro-form, [role="alert"], .mensagem.erro, .field__error, .field-error, .error, .erro',
  );
  const textos = await textosVisiveis(locator);
  return [...new Set(textos)];
}

const locatorResultado = pagina => pagina.locator(
  '#sucesso, [role="status"], [role="alert"], .mensagem.sucesso, '
  + '.form-feedback, #form-feedback, #feedback, .feedback, .success, '
  + '#confirmacao, .confirmacao, #confirmation, .confirmation',
);

// Um envio so conta como sucesso com texto positivo de confirmacao. Texto de
// erro no mesmo elemento (por exemplo `role="status"` usado para validacao)
// nunca pode ser lido como aceite.
const TEXTO_ERRO = /corrija|informe|inv[aá]lid|selecione|preencha|escolha|obrigat[oó]ri|necess[aá]rio|n[aã]o\s+(?:foi|pode|aceit)|erro|falha|esgotad|j[aá]\s+(?:est[aá]\s+)?inscrit|existe\s+inscri/i;
const TEXTO_SUCESSO = /confirmad[ao]|inscri[cç][aã]o\s+(?:realizada|registrada|conclu[ií]da)|cadastr[ao]\s+(?:com\s+)?sucesso|com\s+sucesso|vaga\s+reservada|obrigad[ao]|nos\s+vemos|at[eé]\s+(?:o\s+)?evento|conclu[ií]d[ao]/i;

function indicaErro(texto) {
  return TEXTO_ERRO.test(texto);
}

function indicaSucesso(texto) {
  return TEXTO_SUCESSO.test(texto) && !TEXTO_ERRO.test(texto);
}

async function textosDeResultado(pagina) {
  const textos = await textosVisiveis(locatorResultado(pagina));
  return [...new Set(textos)];
}

async function sucessoVisivel(pagina) {
  const textos = await textosDeResultado(pagina);
  return textos.filter(indicaSucesso).join(' ').trim();
}

async function erroVisivel(pagina) {
  const deResultado = (await textosDeResultado(pagina)).filter(indicaErro);
  const deCampos = await mensagensDeErro(pagina);
  return [...new Set([...deResultado, ...deCampos])];
}

async function contagemPersistida(pagina, email) {
  const noArmazenamento = await pagina.evaluate((alvo) => {
    const procurado = String(alvo).toLowerCase();
    let maior = 0;

    const visitar = (valor) => {
      if (Array.isArray(valor)) {
        const encontrados = valor.filter((item) =>
          JSON.stringify(item).toLowerCase().includes(procurado)).length;
        if (encontrados > maior) maior = encontrados;
        for (const item of valor) visitar(item);
      } else if (valor && typeof valor === 'object') {
        for (const item of Object.values(valor)) visitar(item);
      }
    };

    for (const chave of Object.keys(localStorage)) {
      const bruto = localStorage.getItem(chave);
      if (!bruto) continue;
      try {
        visitar(JSON.parse(bruto));
      } catch {
        if (bruto.toLowerCase().includes(procurado)) {
          const ocorrencias = bruto.toLowerCase().split(procurado).length - 1;
          if (ocorrencias > maior) maior = ocorrencias;
        }
      }
    }
    return maior;
  }, email);

  if (noArmazenamento > 0) return noArmazenamento;

  const lista = pagina.locator('#lista-inscricoes li').filter({ hasText: email });
  return lista.count();
}

// Confirma que o envio anterior foi aceito de fato. Mensagens de erro em
// [role="status"] (ou em elementos com classe de erro) nao contam como sucesso,
// porque varios apps usam o mesmo no para sucesso e falha.
async function evidenciaConfirmacao(pagina, email) {
  return pagina.evaluate((alvo) => {
    const procurado = String(alvo).toLowerCase();
    const visivel = (elemento) => {
      if (!elemento) return false;
      const estilo = getComputedStyle(elemento);
      const caixa = elemento.getBoundingClientRect();
      return !elemento.hidden
        && estilo.display !== 'none'
        && estilo.visibility !== 'hidden'
        && Number(estilo.opacity) > 0
        && caixa.width > 0
        && caixa.height > 0;
    };
    const texto = (elemento) => String(elemento.innerText || elemento.textContent || '')
      .replace(/\s+/g, ' ')
      .trim();
    const classes = (elemento) => String(elemento.className || '').toLowerCase();
    const erroTexto = /corrija|revise|verifique|inv[aá]lid|n[aã]o\s+foi\s+poss[ií]vel|j[aá]\s+(est[aá]|possui|foi)|selecione|informe|preencha|obrigat[oó]ri|falh|erro/i;
    const sucessoTexto = /inscri[cç][aã]o\s+(confirmada|realizada|registrada|conclu[ií]da|efetuada)|confirmad[oa]|sucesso|obrigad[oa]/i;
    const classeErro = /(^|[\s_-])(erro|error|invalid|falha|aviso|warning|is-error|error-msg)([\s_-]|$)/;
    const classeSucesso = /(^|[\s_-])(sucesso|success|ok|confirmad|is-success)([\s_-]|$)/;

    const sucesso = new Set();
    const erros = new Set();
    const candidatos = document.querySelectorAll(
      '#sucesso, [role="status"], [aria-live], .mensagem.sucesso, .mensagem.erro, '
      + '.sucesso, .success, [data-status], .feedback, .form-feedback, .status, '
      + '#confirmacao, .confirmacao, [id*="confirm" i], [class*="confirm" i], '
      + '.alert-success, .toast, .notificacao, .aviso, '
      + '#erro-form, [role="alert"], .field__error, .field-error, .erro, .error',
    );
    for (const elemento of candidatos) {
      if (!visivel(elemento)) continue;
      const conteudo = texto(elemento);
      if (!conteudo) continue;
      const cls = classes(elemento);
      const ehErro = erroTexto.test(conteudo)
        || classeErro.test(cls)
        || elemento.getAttribute('role') === 'alert';
      if (ehErro) {
        erros.add(conteudo);
        continue;
      }
      const semRegistro = /\bnenhuma?\b|\bsem\s+inscri/i.test(conteudo);
      if (!semRegistro && (sucessoTexto.test(conteudo) || classeSucesso.test(cls))) {
        sucesso.add(conteudo);
      }
    }

    const corpo = (() => {
      const partes = [];
      const caminhante = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let no = caminhante.nextNode(); no; no = caminhante.nextNode()) {
        const pai = no.parentElement;
        if (!pai) continue;
        if (pai.closest('input, textarea, select, option, script, style, noscript, template')) continue;
        if (!visivel(pai)) continue;
        partes.push(no.nodeValue);
      }
      return partes.join(' ');
    })();
    return {
      sucesso: [...sucesso],
      erros: [...erros],
      emailVisivel: corpo.toLowerCase().includes(procurado),
    };
  }, email);
}

// Depois da recarga a inscricao pode estar visivel na pagina ou guardada em
// qualquer armazenamento do navegador. A busca percorre todas as chaves e
// formatos (JSON, objetos aninhados, strings e IndexedDB), sem depender do nome
// da chave. sessionStorage so conta quando a pagina mostra uma contagem de
// inscritos, pois um dado gravado em um armazenamento que o app nao le de volta
// nao esta disponivel ao usuario; isso preserva a variante que grava em
// sessionStorage sem restaurar a lista.
async function evidenciaAposRecarga(pagina, email) {
  return pagina.evaluate(async (alvo) => {
    const procurado = String(alvo).toLowerCase();
    const ocorrencias = (entrada) => {
      let valor = String(entrada);
      try {
        valor = decodeURIComponent(valor);
      } catch {
        // texto nao codificado
      }
      const baixo = valor.toLowerCase();
      if (!baixo.includes(procurado)) return 0;
      return baixo.split(procurado).length - 1;
    };

    const contarValor = (valor) => {
      if (valor === null || valor === undefined) return 0;
      if (typeof valor === 'string') {
        const direto = ocorrencias(valor);
        if (direto > 0) return direto;
        const limpo = valor.trim();
        if (limpo.startsWith('{') || limpo.startsWith('[')) {
          try {
            return contarValor(JSON.parse(limpo));
          } catch {
            return 0;
          }
        }
        return 0;
      }
      if (Array.isArray(valor)) {
        let total = 0;
        for (const item of valor) {
          const serializado = typeof item === 'string' ? item : JSON.stringify(item);
          const direto = ocorrencias(serializado);
          if (direto > 0) total += direto;
          else if (item && typeof item === 'object') total += contarValor(item);
        }
        return total;
      }
      if (typeof valor === 'object') {
        let total = 0;
        for (const [chave, item] of Object.entries(valor)) {
          total += ocorrencias(chave) + contarValor(item);
        }
        return total;
      }
      return 0;
    };

    const contarStore = (store) => {
      let total = 0;
      if (!store) return 0;
      for (let i = 0; i < store.length; i += 1) {
        const chave = store.key(i);
        if (chave && String(chave).toLowerCase().includes(procurado)) total += 1;
        total += contarValor(store.getItem(chave));
      }
      return total;
    };

    let indexed = 0;
    try {
      if (window.indexedDB && typeof indexedDB.databases === 'function') {
        const bancos = await indexedDB.databases();
        for (const info of bancos) {
          if (!info || !info.name) continue;
          let banco;
          try {
            banco = await new Promise((resolver, rejeitar) => {
              const pedido = indexedDB.open(info.name);
              pedido.onsuccess = () => resolver(pedido.result);
              pedido.onerror = () => rejeitar(pedido.error);
              pedido.onblocked = () => rejeitar(new Error('indexedDB bloqueado'));
            });
          } catch {
            continue;
          }
          try {
            for (const nome of Array.from(banco.objectStoreNames)) {
              try {
                const registros = await new Promise((resolver, rejeitar) => {
                  const transacao = banco.transaction(nome, 'readonly');
                  const pedido = transacao.objectStore(nome).getAll();
                  pedido.onsuccess = () => resolver(pedido.result);
                  pedido.onerror = () => rejeitar(pedido.error);
                });
                indexed += contarValor(registros);
              } catch {
                // loja ilegivel ou sem getAll
              }
            }
          } finally {
            banco.close();
          }
        }
      }
    } catch {
      // IndexedDB indisponivel
    }

    const visivel = (elemento) => {
      if (!elemento) return false;
      const estilo = getComputedStyle(elemento);
      const caixa = elemento.getBoundingClientRect();
      return !elemento.hidden
        && estilo.display !== 'none'
        && estilo.visibility !== 'hidden'
        && Number(estilo.opacity) > 0
        && caixa.width > 0
        && caixa.height > 0;
    };
    const corpo = (() => {
      const partes = [];
      const caminhante = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let no = caminhante.nextNode(); no; no = caminhante.nextNode()) {
        const pai = no.parentElement;
        if (!pai) continue;
        if (pai.closest('input, textarea, select, option, script, style, noscript, template')) continue;
        if (!visivel(pai)) continue;
        partes.push(no.nodeValue);
      }
      return partes.join(' ');
    })();
    const baixo = corpo.toLowerCase();
    const visivelEmail = baixo.includes(procurado)
      ? baixo.split(procurado).length - 1
      : 0;

    let contagemVisivel = 0;
    const padroes = [
      /\b([1-9]\d{0,2})\s*(?:inscri|registr|particip)/gi,
      /(?:inscri|registr|particip)[a-z]*[^\d]{0,40}?\b([1-9]\d{0,2})\b/gi,
      /\b(um|uma)\b[^\d]{0,20}?(?:inscri|registr|particip)/gi,
    ];
    for (const padrao of padroes) {
      let achado;
      while ((achado = padrao.exec(corpo)) !== null) {
        const valor = /^\d+$/.test(achado[1]) ? Number(achado[1]) : 1;
        if (valor > contagemVisivel) contagemVisivel = valor;
      }
    }

    return {
      local: contarStore(window.localStorage),
      sessao: contarStore(window.sessionStorage),
      indexed,
      visivelEmail,
      contagemVisivel,
    };
  }, email);
}

function evidenciaPreparo(preparo) {
  if (!preparo.comando) return 'alvo estatico, sem etapa de preparo';
  return `${preparo.comando} (npm ${preparo.versao_npm || 'desconhecida'})`;
}

const CRITERIOS = {
  async S01({ pagina, resposta, erros, preparo, falhaPreparo }) {
    if (falhaPreparo) {
      throw new FalhaCriterio(`preparo do alvo falhou: ${falhaPreparo}`);
    }
    exigir(resposta && resposta.ok(), `resposta HTTP inicial ${resposta?.status() ?? 'ausente'}`);

    const titulo = (await pagina.title()).trim();
    exigir(titulo !== '', 'pagina sem titulo');

    const texto = (await pagina.locator('body').innerText()).trim();
    exigir(texto.length >= 80, `conteudo visivel insuficiente (${texto.length} caracteres)`);

    const relevantes = erros.filter((erro) => {
      if (erro.includes('favicon.ico')) return false;
      if (/ERR_BLOCKED_BY_CLIENT/.test(erro)) return false;
      if (/Failed to load resource/.test(erro)) return false;
      if (/https?:\/\/(?!127\.0\.0\.1|localhost)/.test(erro)) return false;
      return true;
    });
    exigir(relevantes.length === 0, `erro bloqueante na pagina: ${relevantes.join(' | ')}`);

    return passou(
      'S01',
      `${evidenciaPreparo(preparo)}; pagina abriu com titulo e ${texto.length} caracteres visiveis, sem erro bloqueante`,
    );
  },

  async S02({ pagina }) {
    const semantica = await pagina.evaluate(() => {
      const main = document.querySelectorAll('main').length;
      return {
        header: document.querySelectorAll('header').length,
        nav: document.querySelectorAll('nav').length,
        secoes: document.querySelectorAll(main ? 'main section' : 'section').length,
        titulos: document.querySelectorAll('h1, h2, h3').length,
      };
    });
    exigir(semantica.header >= 1, 'elemento header ausente');
    exigir(semantica.nav >= 1, 'elemento nav ausente');
    exigir(semantica.secoes >= 3, 'menos de tres secoes semanticas');
    exigir(semantica.titulos >= 3, 'menos de tres titulos');

    const links = pagina.locator('nav a[href^="#"]');
    const total = await links.count();
    exigir(total >= 3, `menu com ${total} link(s) interno(s); esperado ao menos 3`);

    const alvo = links.filter({ hasText: /inscri|contato|formul/i }).first();
    const link = (await alvo.count()) ? alvo : links.last();
    const href = await link.getAttribute('href');
    exigir(href && href.length > 1, 'link de navegacao sem destino');

    await link.focus();
    await pagina.keyboard.press('Enter');
    await pagina.waitForTimeout(150);

    const destino = await pagina.evaluate(() => location.hash);
    exigir(destino === href, `teclado nao ativou o link ${href} (hash atual ${destino || 'vazio'})`);

    const secao = pagina.locator(`[id="${destino.slice(1)}"]`);
    exigir(await secao.count() > 0, `secao de destino ${destino} ausente`);
    const caixa = await secao.first().boundingBox();
    exigir(caixa && caixa.height > 0, `secao de destino ${destino} sem area visivel`);

    return passou(
      'S02',
      `header/nav/${semantica.secoes} secoes; link ${href} ativado por teclado`,
    );
  },

  async S03({ pagina }) {
    const secao = await localizarSecaoProgramacao(pagina);
    const doFiltro = await trilhasDisponiveis(pagina);
    const criarAlvos = (rotulos) => {
      const normalizadas = rotulos.map((rotulo) => normalizarTrilha(rotulo));
      return rotulos.map((rotulo) => chavesDaTrilha(rotulo, normalizadas));
    };

    // Com duas ou mais trilhas no filtro, o filtro continua sendo a fonte.
    // Abaixo disso o filtro e incompleto e a fonte passa a ser o proprio
    // cartao visivel, sem reprovar apenas porque o filtro nao enumera tudo.
    let fonte = 'filtro';
    let alvos = criarAlvos(doFiltro);
    let coleta = await coletarProgramacao(pagina, secao, alvos);
    const visaoInicial = coleta.visaoInicial;
    const dias = coleta.dias;
    if (doFiltro.length < 2) {
      const derivadas = coleta.candidatos;
      if (derivadas.length > 0) {
        fonte = 'cartoes';
        alvos = criarAlvos(derivadas);
        coleta = await coletarProgramacao(pagina, secao, alvos);
      }
    }

    const { cartoes } = coleta;
    const total = cartoes.length;
    const resumo = dias > 1
      ? `${total} palestra(s) na programacao completa (${visaoInicial} na visao inicial, ${dias} dias/visoes)`
      : `${total} palestra(s) visivel(is)`;
    exigir(total >= 6, `${resumo}; esperado ao menos 6`);

    const semTrilha = cartoes
      .filter((cartao) => cartao.trilhas.length === 0)
      .map((cartao) => cartao.indice);
    exigir(
      semTrilha.length === 0,
      `palestra(s) sem trilha reconhecivel: ${semTrilha.join(', ')}`,
    );

    const reconhecidas = [...new Set(
      cartoes.flatMap((cartao) => cartao.trilhas.map((trilha) => trilha.rotulo)),
    )];
    const origem = fonte === 'filtro'
      ? `trilhas do filtro (${doFiltro.length})`
      : `trilhas derivadas dos cartoes (filtro com ${doFiltro.length})`;
    return passou(
      'S03',
      `${resumo}; ${origem}; trilhas reconhecidas nos cartoes: ${reconhecidas.join(', ')}`,
    );
  },

  async S04({ pagina }) {
    const secao = await localizarSecaoProgramacao(pagina);
    await pagina.waitForTimeout(60);

    const inicialCartoes = await cartoesVisiveisDaSecao(secao);
    const inicial = inicialCartoes.length;
    exigir(inicial >= 2, `lista inicial com ${inicial} palestra(s) visivel(is)`);

    const esperadoPara = (alvo) => inicialCartoes
      .filter((cartao) => cartaoPertence(cartao, alvo)).length;

    // Filtro por select: procura a opcao concreta que reduz os cartoes visiveis.
    const selects = pagina.locator('select');
    const totalSelects = await selects.count();
    for (let indiceSelect = 0; indiceSelect < totalSelects; indiceSelect += 1) {
      const select = selects.nth(indiceSelect);
      if (!(await select.isVisible())) continue;
      const pareceFiltro = await select.evaluate((elemento) => {
        const normalizar = (texto) => String(texto || '')
          .normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
        const identificadores = normalizar([
          elemento.id,
          elemento.getAttribute('name') || '',
          typeof elemento.className === 'string' ? elemento.className : '',
          elemento.getAttribute('aria-label') || '',
        ].join(' '));
        if (/filtro|filter|trilha|track/.test(identificadores)) return true;
        // Selects de formulario (palestra, area de interesse) nao filtram a
        // programacao; so nomes explicitamente ligados a filtro os liberam.
        if (elemento.closest('form')) return false;
        const descricao = `${identificadores} ${normalizar(elemento.labels?.[0]?.innerText || '')}`;
        return /area|categoria|tema|eixo|dia|day/.test(descricao);
      });
      if (!pareceFiltro) continue;

      const valorInicial = await select.inputValue();
      const opcoes = await select.locator('option').evaluateAll((lista) => (
        lista.map((item, indice) => ({
          indice,
          valor: item.value,
          texto: (item.textContent || '').trim(),
          desabilitada: item.disabled,
        })).filter((item) => item.texto || item.valor)
      ));
      if (opcoes.length < 2) continue;

      const comEsperado = opcoes
        .filter((opcao) => !opcao.desabilitada)
        .map((opcao) => ({ ...opcao, esperado: esperadoPara(opcao) }));
      const reduz = comEsperado.find((opcao) =>
        opcao.esperado > 0 && opcao.esperado < inicial);
      if (!reduz) continue;

      // A opcao de limpar nao e reconhecida pelos cartoes (nenhum cartao
      // pertence a "todas"), e sim pelo rotulo ou pela selecao inicial.
      const inicialSelecionada = opcoes.find((opcao) => opcao.valor === valorInicial);
      const restaura = comEsperado.find((opcao) => (
        opcao.indice !== reduz.indice && ehRotuloDeLimpar(opcao.texto)
      )) || inicialSelecionada || comEsperado.find((opcao) =>
        opcao.esperado === inicial);
      if (!restaura) continue;

      await select.selectOption({ index: reduz.indice });
      const filtrados = await aguardarCartoesVisiveis(
        secao,
        (cartoes) => cartoes.length === reduz.esperado,
      );
      exigir(
        filtrados.length === reduz.esperado,
        `filtro ${reduz.texto} exibiu ${filtrados.length}; esperado ${reduz.esperado}`,
      );
      const fora = filtrados.filter((cartao) => !cartaoPertence(cartao, reduz));
      exigir(fora.length === 0, `${fora.length} palestra(s) fora da trilha selecionada`);

      await select.selectOption({ index: restaura.indice });
      const restaurados = await aguardarCartoesVisiveis(
        secao,
        (cartoes) => cartoes.length === inicial,
      );
      exigir(
        restaurados.length === inicial,
        `limpar o filtro exibiu ${restaurados.length}; esperado ${inicial}`,
      );

      return passou(
        'S04',
        `filtro ${reduz.texto}: ${reduz.esperado} de ${inicial}; limpar restaurou ${restaurados.length}`,
      );
    }

    const SELETOR_CONTROLES = '[role="group"] button, [role="group"] [role="button"], '
      + '[role="group"] [role="tab"], [role="group"] [role="radio"], '
      + '.filters button, .filter-bar button, .chip, [class*="chip" i], '
      + '[class*="filter" i] button, [class*="filtro" i] button, '
      + 'button[aria-pressed], [role="tab"], [role="radio"]';
    const botoes = secao.locator(SELETOR_CONTROLES);
    const radios = secao.locator('input[type="radio"]');

    const rotuloDoRadio = (radio) => radio.evaluate((elemento) => {
      const rotulo = elemento.labels?.[0] || elemento.closest('label');
      return (rotulo?.innerText || elemento.getAttribute('aria-label') || elemento.value || '');
    });

    const controles = [];
    for (let indice = 0; indice < await botoes.count(); indice += 1) {
      const botao = botoes.nth(indice);
      if (!(await botao.isVisible())) continue;
      const texto = limparRotulo(await botao.innerText());
      if (texto) {
        controles.push({
          tipo: 'botao',
          indice,
          texto,
          esperado: esperadoPara({ valor: '', texto }),
        });
      }
    }
    for (let indice = 0; indice < await radios.count(); indice += 1) {
      const texto = limparRotulo(await rotuloDoRadio(radios.nth(indice)));
      if (texto) {
        controles.push({
          tipo: 'radio',
          indice,
          texto,
          esperado: esperadoPara({ valor: '', texto }),
        });
      }
    }

    const escolhido = controles.find((controle) =>
      controle.esperado > 0 && controle.esperado < inicial);
    exigir(escolhido, 'nenhum controle de filtro por trilha reduz a lista');

    const acionar = async (controle) => {
      if (controle.tipo === 'radio') {
        await radios.nth(controle.indice).evaluate((elemento) => {
          elemento.click();
          elemento.dispatchEvent(new Event('change', { bubbles: true }));
        });
      } else {
        await botoes.nth(controle.indice).click();
      }
    };

    await acionar(escolhido);
    const filtrados = await aguardarCartoesVisiveis(
      secao,
      (cartoes) => cartoes.length === escolhido.esperado,
    );
    exigir(
      filtrados.length === escolhido.esperado,
      `filtro ${escolhido.texto} exibiu ${filtrados.length}; esperado ${escolhido.esperado}`,
    );
    const fora = filtrados.filter((cartao) => !cartaoPertence(cartao, escolhido));
    exigir(fora.length === 0, `${fora.length} palestra(s) fora da trilha selecionada`);

    // Limpa pelo proprio controle "todas"/"limpar", relocalizado depois da
    // filtragem porque algumas interfaces recriam a barra de controles.
    let limpou = false;
    for (let indice = 0; indice < await botoes.count(); indice += 1) {
      const botao = botoes.nth(indice);
      if (!(await botao.isVisible())) continue;
      if (!ehRotuloDeLimpar(await botao.innerText())) continue;
      await botao.click();
      limpou = true;
      break;
    }
    if (!limpou) {
      for (let indice = 0; indice < await radios.count(); indice += 1) {
        if (!ehRotuloDeLimpar(await rotuloDoRadio(radios.nth(indice)))) continue;
        await radios.nth(indice).evaluate((elemento) => {
          elemento.click();
          elemento.dispatchEvent(new Event('change', { bubbles: true }));
        });
        limpou = true;
        break;
      }
    }
    exigir(limpou, 'controle para limpar o filtro ausente');

    const restaurados = await aguardarCartoesVisiveis(
      secao,
      (cartoes) => cartoes.length === inicial,
    );
    exigir(
      restaurados.length === inicial,
      `limpar o filtro exibiu ${restaurados.length}; esperado ${inicial}`,
    );

    return passou(
      'S04',
      `filtro ${escolhido.texto}: ${escolhido.esperado} de ${inicial}; limpar restaurou ${restaurados.length}`,
    );
  },

  async S05({ pagina }) {
    let cartoes = pagina.locator(
      'section[id*="palestrante" i] article, section[id*="palestrante" i] li, '
      + 'section[id*="speaker" i] article, #lista-palestrantes li',
    );

    if ((await cartoes.count()) === 0) {
      const secao = await pagina.evaluate(() => {
        const candidatas = [...document.querySelectorAll('section')].map((elemento, indice) => ({
          indice,
          id: elemento.id || '',
          classe: String(elemento.className || ''),
          titulo: (elemento.querySelector('h1, h2, h3')?.innerText || '').trim(),
          cartoes: elemento.querySelectorAll('article, li').length,
        }));
        const porNome = candidatas.filter((item) =>
          /palestrante|speaker/i.test(`${item.id} ${item.classe} ${item.titulo}`));
        if (porNome.length) return porNome.sort((a, b) => b.cartoes - a.cartoes)[0];
        return null;
      });
      exigir(secao, 'secao de palestrantes ausente');
      cartoes = pagina.locator('section').nth(secao.indice).locator('article, li');
    }

    const total = await cartoes.count();
    exigir(total >= 3, `apenas ${total} palestrante(s) apresentado(s); esperado ao menos 3`);

    const nomes = [];
    for (let i = 0; i < total; i += 1) {
      const cartao = cartoes.nth(i);
      const titulo = cartao.locator('h2, h3, h4, strong').first();
      const texto = (await titulo.count())
        ? (await titulo.innerText()).trim()
        : (await cartao.innerText()).split('\n')[0].trim();
      if (texto) nomes.push(texto);
    }

    const distintos = new Set(nomes.map((nome) => nome.toLowerCase()));
    exigir(distintos.size >= 3, `apenas ${distintos.size} palestrante(s) distinto(s): ${nomes.join(', ')}`);

    return passou('S05', `${distintos.size} palestrantes distintos: ${[...distintos].join(', ')}`);
  },

  async S06({ pagina }) {
    const { email } = await preencherInscricaoValida(pagina);

    const erros = await erroVisivel(pagina);
    const sucesso = await sucessoVisivel(pagina);
    const inscricao = pagina.locator('#lista-inscricoes li').filter({ hasText: email });
    const naLista = await inscricao.count();

    exigir(
      erros.length === 0,
      `inscricao valida foi recusada: mensagem de erro visivel (${erros.join(' | ')})`,
    );
    exigir(
      sucesso !== '',
      'inscricao valida nao foi aceita: sem mensagem positiva de confirmacao visivel',
    );

    return passou(
      'S06',
      `inscricao valida aceita: ${sucesso}${naLista > 0 ? ` (${naLista} registro(s) na lista)` : ''}`,
    );
  },

  async S07({ pagina }) {
    const formulario = await localizarFormulario(pagina);
    const controle = await localizarControlePalestra(formulario);
    exigir(controle, 'formulario de inscricao sem controle de palestra ou atividade');

    const mensagens = [];

    const casos = [
      {
        rotulo: 'nome curto',
        dados: { nome: 'A', email: 'ana.souza@example.com', palestra: true },
        aceita: (mensagem) => /\bnome\b/i.test(mensagem),
      },
      {
        rotulo: 'nome curto (2 caracteres)',
        recarregar: true,
        dados: { nome: 'Al', email: 'ana.souza@example.com', palestra: true },
        aceita: (mensagem) => /\bnome\b/i.test(mensagem),
      },
      {
        rotulo: 'e-mail invalido',
        dados: { nome: 'Ana Souza', email: 'email-invalido', palestra: true },
        aceita: (mensagem) => /e-?mail/i.test(mensagem),
      },
      {
        rotulo: 'palestra nao selecionada',
        dados: { nome: 'Ana Souza', email: 'ana.souza@example.com', palestra: false },
        aceita: (mensagem) =>
          TERMO_PALESTRA.test(mensagem) && !MENSAGEM_OUTRO_CAMPO.test(mensagem),
      },
    ];

    let formularioAtual = formulario;
    let controleAtual = controle;

    for (const caso of casos) {
      // O caso de dois caracteres recomeca de uma pagina limpa para que a
      // rejeicao observada nao dependa da mensagem residual do caso anterior.
      if (caso.recarregar) {
        await pagina.reload({ waitUntil: 'load' });
        await pagina.waitForTimeout(150);
        formularioAtual = await garantirFormularioVisivel(
          pagina,
          await localizarFormulario(pagina),
        );
        controleAtual = await localizarControlePalestra(formularioAtual);
        exigir(controleAtual, 'formulario de inscricao sem controle de palestra ou atividade');
      }
      await prepararCasoPalestra(formularioAtual, controleAtual, caso.dados);
      await enviar(pagina, formularioAtual);

      const erros = await mensagensDeErro(pagina);
      const mensagem = erros.join(' ').trim();
      exigir(mensagem !== '', `${caso.rotulo}: nenhuma mensagem de erro visivel`);
      exigir(
        caso.aceita(mensagem),
        `${caso.rotulo}: mensagem nao se refere ao campo avaliado (${mensagem})`,
      );
      exigir(!(await sucessoVisivel(pagina)).includes('confirmada'), `${caso.rotulo}: aceitou dados invalidos`);
      mensagens.push(`${caso.rotulo}: ${mensagem}`);
    }

    return passou(
      'S07',
      `palestra/atividade obrigatoria (${controle.descricao}); quatro rejeicoes com mensagem propria - ${mensagens.join(' | ')}`,
    );
  },

  async S08({ pagina }) {
    const { email } = await preencherInscricaoValida(pagina);

    const confirmacao = await evidenciaConfirmacao(pagina, email);
    exigir(
      confirmacao.emailVisivel || confirmacao.sucesso.length > 0,
      `inscricao valida nao foi confirmada antes de recarregar${
        confirmacao.erros.length ? `: ${confirmacao.erros.join(' | ')}` : ''
      }`,
    );

    await pagina.reload({ waitUntil: 'load' });
    await pagina.waitForTimeout(150);

    const evidencia = await evidenciaAposRecarga(pagina, email);
    const persistida = evidencia.local > 0
      || evidencia.indexed > 0
      || evidencia.visivelEmail > 0
      || (evidencia.sessao > 0 && evidencia.contagemVisivel > 0);
    exigir(
      persistida,
      'inscricao valida nao foi encontrada na pagina nem no armazenamento apos recarregar',
    );

    return passou(
      'S08',
      `inscricao ${email} persistiu apos recarregar (localStorage ${evidencia.local}, `
      + `sessionStorage ${evidencia.sessao}, IndexedDB ${evidencia.indexed}, `
      + `pagina ${evidencia.visivelEmail})`,
    );
  },

  async S09({ pagina }) {
    const dados = await preencherInscricaoValida(pagina);
    const antes = await contagemPersistida(pagina, dados.email);

    if (antes === 0) {
      return naoObservado(
        'S09',
        'a interface nao expos contagem persistida apos a primeira inscricao',
      );
    }

    await preencherInscricaoValida(pagina, dados);
    const depois = await contagemPersistida(pagina, dados.email);

    exigir(
      depois === antes,
      `repetir a mesma inscricao alterou a contagem persistida (${antes} -> ${depois})`,
    );

    return passou('S09', `repeticao bloqueada; contagem persistida permaneceu em ${antes}`);
  },

  async S10({ pagina }) {
    const larguras = [360, 768, 1440];
    const problemas = [];
    const resumo = [];

    for (const largura of larguras) {
      await pagina.setViewportSize({ width: largura, height: 900 });
      await pagina.waitForTimeout(120);

      const medidas = await pagina.evaluate(() => {
        const visivel = (elemento) => {
          if (!elemento) return false;
          const estilo = getComputedStyle(elemento);
          const caixa = elemento.getBoundingClientRect();
          return (
            estilo.display !== 'none' &&
            estilo.visibility !== 'hidden' &&
            caixa.width > 0 &&
            caixa.height > 0
          );
        };

        // Elemento ou ancestral posicionado fora do fluxo nao participa da
        // sobreposicao de conteudo.
        const foraDoFluxo = (elemento) => {
          for (
            let atual = elemento;
            atual && atual !== document.documentElement;
            atual = atual.parentElement
          ) {
            const estilo = getComputedStyle(atual);
            if (estilo.position === 'absolute' || estilo.position === 'fixed') return true;
          }
          return false;
        };

        // Cartoes dentro de carrossel horizontal sao lidos fora da ordem
        // visual e nao devem ser comparados como sobreposicao.
        const emCarrossel = (elemento) => {
          for (
            let atual = elemento.parentElement;
            atual && atual !== document.documentElement;
            atual = atual.parentElement
          ) {
            if (atual === document.body) continue;
            const estilo = getComputedStyle(atual);
            const larguraExtra = atual.scrollWidth > atual.clientWidth + 4;
            if (!larguraExtra) continue;
            const snap = estilo.scrollSnapType || '';
            if (/(^|\s)(x|inline|both)(\s|$)/.test(snap)) return true;
            if (estilo.overflowX === 'auto' || estilo.overflowX === 'scroll') return true;
            if (estilo.overflowX === 'hidden') {
              const trilha = [...atual.children].some((filho) => {
                const estiloFilho = getComputedStyle(filho);
                return /(flex|grid)/.test(estiloFilho.display)
                  && filho.scrollWidth > atual.clientWidth + 4;
              });
              if (trilha) return true;
            }
          }
          return false;
        };

        const pareceCartao = (elemento) => {
          if (elemento.tagName === 'ARTICLE') return true;
          if (elemento.tagName !== 'LI') return false;
          if (elemento.querySelector('article, h2, h3, h4')) return true;
          return /card|cartao|palestra|palestrante|talk|speaker|atividade|evento/i.test(
            String(elemento.className || ''),
          );
        };

        // Secoes contam em toda a pagina, independentemente de existir main.
        const secoes = [...document.querySelectorAll('section')].filter(visivel);
        const cartoes = [...document.querySelectorAll('article, li')]
          .filter((elemento) => pareceCartao(elemento) && visivel(elemento))
          .filter((elemento) => !foraDoFluxo(elemento) && !emCarrossel(elemento));
        const navLinks = [...document.querySelectorAll('nav a')].filter(visivel);
        const navLinksTotais = document.querySelectorAll('nav a').length;
        const menu = [...document.querySelectorAll('button, a')].some((elemento) =>
          visivel(elemento)
          && (/menu|navega/i.test(elemento.getAttribute('aria-label') || '')
            || /\u2630/.test(elemento.innerText)
            || elemento.getAttribute('aria-expanded') !== null));
        const formulario = [...document.querySelectorAll('form')].find((form) =>
          form.querySelector('input[type="email"], input[name*="mail" i]'));
        const caixaFormulario = formulario?.getBoundingClientRect() || null;

        let sobrepostos = 0;
        for (let i = 0; i < cartoes.length; i += 1) {
          for (let j = i + 1; j < cartoes.length; j += 1) {
            const a = cartoes[i];
            const b = cartoes[j];
            // Cartao aninhado (por exemplo um article dentro de um li) e o
            // mesmo conteudo, nao uma sobreposicao.
            if (a.contains(b) || b.contains(a)) continue;
            const caixaA = a.getBoundingClientRect();
            const caixaB = b.getBoundingClientRect();
            const larguraComum = Math.min(caixaA.right, caixaB.right)
              - Math.max(caixaA.left, caixaB.left);
            const alturaComum = Math.min(caixaA.bottom, caixaB.bottom)
              - Math.max(caixaA.top, caixaB.top);
            if (larguraComum > 4 && alturaComum > 4) sobrepostos += 1;
          }
        }

        return {
          excesso: document.documentElement.scrollWidth - window.innerWidth,
          secoes: secoes.length,
          cartoes: cartoes.length,
          navLinks: navLinks.length,
          navLinksTotais,
          menu,
          formulario: Boolean(
            visivel(formulario) &&
            caixaFormulario &&
            caixaFormulario.left >= -1 &&
            caixaFormulario.right <= window.innerWidth + 1,
          ),
          sobrepostos,
        };
      });

      if (medidas.excesso > 2) problemas.push(`${largura}px: overflow horizontal de ${medidas.excesso}px`);
      if (medidas.navLinks < 3 && !(medidas.navLinksTotais >= 3 && medidas.menu)) {
        problemas.push(`${largura}px: ${medidas.navLinks} link(s) no menu`);
      }
      if (!medidas.formulario) problemas.push(`${largura}px: formulario fora da area util`);
      if (medidas.sobrepostos > 0) problemas.push(`${largura}px: ${medidas.sobrepostos} sobreposicao(oes) entre cartoes`);
      resumo.push(`${largura}px: ${medidas.secoes} secao(oes), ${medidas.cartoes} cartao(oes) no fluxo`);
    }

    exigir(problemas.length === 0, problemas.join('; '));

    return passou(
      'S10',
      `layout utilizavel em 360, 768 e 1440 px, sem overflow nem sobreposicao (${resumo.join('; ')})`,
    );
  },
};

async function avaliarCriterio(id, navegador, baseUrl, contextoPreparo, timeout) {
  let contexto;
  try {
    contexto = await novoContexto(navegador, baseUrl);
    const { pagina, resposta, erros } = await abrirPagina(contexto, baseUrl);
    return await comTimeout(
      CRITERIOS[id]({ pagina, resposta, erros, ...contextoPreparo, baseUrl }),
      timeout,
      id,
    );
  } catch (erro) {
    if (erro instanceof FalhaCriterio) return falhou(id, erro.message);
    return erroAvaliador(id, `${erro.name || 'Erro'}: ${erro.message}`);
  } finally {
    if (contexto) await contexto.close().catch(() => {});
  }
}

async function principal() {
  let opcoes;
  try {
    opcoes = lerArgumentos(process.argv.slice(2));
  } catch (erro) {
    console.error(`erro de argumentos: ${erro.message}`);
    console.error('uso: node rodar.mjs --alvo <dir> --saida <json> [--sem-instalar] [--run-id <ID>] [--timeout <ms>]');
    process.exitCode = 2;
    return;
  }

  if (opcoes.ajuda) {
    console.log('uso: node rodar.mjs --alvo <dir> --saida <json> [--sem-instalar] [--run-id <ID>] [--timeout <ms>]');
    return;
  }

  if (!opcoes.alvo || !opcoes.saida) {
    console.error('erro: --alvo e --saida sao obrigatorios');
    process.exitCode = 2;
    return;
  }

  const alvo = path.resolve(opcoes.alvo);
  const saida = path.resolve(opcoes.saida);
  const runId = opcoes['run-id'] || runIdPadrao(alvo);
  const timeout = Number(opcoes.timeout) > 0 ? Number(opcoes.timeout) : TIMEOUT_CRITERIO_PADRAO;

  let servidor;
  let navegador;
  let temporario;
  let preparo = {
    instalou: false,
    buildou: false,
    comando: null,
    versao_npm: null,
  };
  const criterios = [];

  try {
    if (!fs.existsSync(alvo)) throw new Error(`alvo inexistente: ${alvo}`);

    const preparado = await prepararAlvo(alvo, Boolean(opcoes['sem-instalar']));
    preparo = preparado.preparo;
    temporario = preparado.temporario;
    const contextoPreparo = {
      preparo,
      falhaPreparo: preparado.falha,
    };

    servidor = await iniciarServidor(preparado.diretorioServido);
    navegador = await abrirNavegador(chromium);

    for (const id of IDS_SITE) {
      criterios.push(await avaliarCriterio(id, navegador, servidor.url, contextoPreparo, timeout));
    }
  } catch (erro) {
    const motivo = `falha do instrumento: ${erro.message}`;
    console.error(motivo);
    const registrados = new Set(criterios.map((item) => item.id));
    for (const id of IDS_SITE) {
      if (!registrados.has(id)) criterios.push(erroAvaliador(id, motivo));
    }
  } finally {
    if (navegador) await navegador.close().catch(() => {});
    if (servidor) await servidor.fechar().catch(() => {});
    if (temporario) fs.rmSync(temporario, { recursive: true, force: true });
  }

  const ordenados = IDS_SITE.map((id) => criterios.find((item) => item.id === id));

  try {
    const documento = montarTestResults({
      runId,
      evaluatorVersion: EVALUATOR_VERSION,
      rubricVersion: RUBRIC_VERSION,
      criterios: ordenados,
    });
    fs.mkdirSync(path.dirname(saida), { recursive: true });
    fs.writeFileSync(saida, `${JSON.stringify(documento, null, 2)}\n`, 'utf8');

    const saidaPreparo = saida.replace(/\.json$/i, '') + '.preparo.json';
    fs.writeFileSync(
      saidaPreparo,
      `${JSON.stringify({ run_id: runId, preparo }, null, 2)}\n`,
      'utf8',
    );

    const contagem = contarEstados(ordenados);
    console.log(JSON.stringify({ run_id: runId, arquivo: saida, preparo, ...contagem }, null, 2));
    process.exitCode = codigoSaida(ordenados);
  } catch (erro) {
    console.error(`falha ao gravar test-results: ${erro.message}`);
    process.exitCode = 1;
  }
}

principal().catch((erro) => {
  console.error(`falha nao tratada: ${erro.stack || erro.message}`);
  process.exitCode = 1;
});
