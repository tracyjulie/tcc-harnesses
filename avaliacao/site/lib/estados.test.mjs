// Teste da copia local do contrato de estados. Cada avaliador tem a sua copia,
// sem importar codigo executavel de outro cenario.

import test from 'node:test';
import assert from 'node:assert/strict';

import {
  ESTADOS,
  contarEstados,
  codigoSaida,
  criterio,
  erroAvaliador,
  falhou,
  montarTestResults,
  naoObservado,
  passou,
} from './estados.mjs';

const IDS = ['S01', 'S02', 'S03', 'S04', 'S05', 'S06', 'S07', 'S08', 'S09', 'S10'];

test('quatro estados do contrato', () => {
  assert.deepEqual(Object.values(ESTADOS).sort(), [
    'ERRO_AVALIADOR',
    'FAIL',
    'NAO_OBSERVADO',
    'PASS',
  ]);
});

test('criterio PASS e FAIL exigem observado_em', () => {
  const aprovado = passou('S01', 'evidencia');
  const reprovado = falhou('S02', 'evidencia');
  assert.equal(aprovado.estado, 'PASS');
  assert.match(aprovado.observado_em, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
  assert.equal(reprovado.estado, 'FAIL');
  assert.match(reprovado.observado_em, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/);
});

test('NAO_OBSERVADO e ERRO_AVALIADOR tem observado_em nulo', () => {
  assert.equal(naoObservado('S03', 'interface oculta').observado_em, null);
  assert.equal(erroAvaliador('S04', 'timeout').observado_em, null);
});

test('estado ou formato de id invalido e recusado', () => {
  assert.throws(() => criterio('S01', 'APROVADO', 'x'));
  assert.throws(() => criterio('S1', 'PASS', 'x'));
  assert.throws(() => criterio('s01', 'PASS', 'x'));
});

test('montarTestResults exige dez ids do protocolo', () => {
  const criterios = IDS.map((id) => passou(id, 'evidencia'));
  const documento = montarTestResults({
    runId: 'SITE-TESTE-P1-R1',
    evaluatorVersion: '1.0.0',
    rubricVersion: '1.0',
    criterios,
  });
  assert.equal(documento.criterios.length, 10);
  assert.throws(() => montarTestResults({
    runId: 'SITE-TESTE-P1-R1',
    evaluatorVersion: '1.0.0',
    rubricVersion: '1.0',
    criterios: criterios.slice(0, 9),
  }));
  const alheio = passou('X01', 'evidencia');
  assert.equal(alheio.id, 'X01');
  assert.throws(() => montarTestResults({
    runId: 'SITE-TESTE-P1-R1',
    evaluatorVersion: '1.0.0',
    rubricVersion: '1.0',
    criterios: [alheio, ...criterios.slice(1)],
  }), /criterio ausente: S01/);
});

test('codigo de saida so difere de zero em ERRO_AVALIADOR', () => {
  const aprovado = IDS.map((id) => passou(id, 'evidencia'));
  const comErro = [...aprovado.slice(0, 9), erroAvaliador('S10', 'timeout')];
  assert.equal(codigoSaida(aprovado), 0);
  assert.notEqual(codigoSaida(comErro), 0);
  assert.equal(contarEstados(comErro).ERRO_AVALIADOR, 1);
});
