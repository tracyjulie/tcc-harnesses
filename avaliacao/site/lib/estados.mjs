// Os quatro estados do contrato compartilhado. Nenhum estado e convertido em
// outro: NAO_OBSERVADO nao vira zero nem aprovacao; ERRO_AVALIADOR nao vira
// FAIL nem zero. A montagem do arquivo `test-results` segue
// contrato/esquema.json e contrato/estados.md.

export const ESTADOS = Object.freeze({
  PASS: 'PASS',
  FAIL: 'FAIL',
  NAO_OBSERVADO: 'NAO_OBSERVADO',
  ERRO_AVALIADOR: 'ERRO_AVALIADOR',
});

export const IDS_SITE = Object.freeze([
  'S01', 'S02', 'S03', 'S04', 'S05',
  'S06', 'S07', 'S08', 'S09', 'S10',
]);

const ID_VALIDO = /^[A-Z][0-9]{2}$/;
const DATA_UTC = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/;

export function agoraUTC() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function exigirTexto(valor, campo) {
  if (typeof valor !== 'string' || valor.trim() === '') {
    throw new Error(`${campo} deve ser texto nao vazio`);
  }
  return valor.trim();
}

/**
 * Monta um criterio. Para PASS/FAIL `observadoEm` e o instante da observacao;
 * para NAO_OBSERVADO/ERRO_AVALIADOR e sempre null.
 */
export function criterio(id, estado, evidencia, observadoEm = null) {
  if (!ID_VALIDO.test(id)) throw new Error(`id de criterio invalido: ${id}`);
  if (!Object.values(ESTADOS).includes(estado)) {
    throw new Error(`estado invalido para ${id}: ${estado}`);
  }
  const prova = exigirTexto(evidencia, `evidencia de ${id}`);

  if (estado === ESTADOS.PASS || estado === ESTADOS.FAIL) {
    const instante = observadoEm || agoraUTC();
    if (!DATA_UTC.test(instante)) {
      throw new Error(`observado_em invalido para ${id}: ${instante}`);
    }
    return { id, estado, evidencia: prova, observado_em: instante };
  }

  return { id, estado, evidencia: prova, observado_em: null };
}

export function passou(id, evidencia, observadoEm = null) {
  return criterio(id, ESTADOS.PASS, evidencia, observadoEm);
}

export function falhou(id, evidencia, observadoEm = null) {
  return criterio(id, ESTADOS.FAIL, evidencia, observadoEm);
}

export function naoObservado(id, motivo) {
  return criterio(id, ESTADOS.NAO_OBSERVADO, motivo, null);
}

export function erroAvaliador(id, motivo) {
  return criterio(id, ESTADOS.ERRO_AVALIADOR, motivo, null);
}

/** Monta o documento `test-results` completo, exigindo exatamente dez ids. */
export function montarTestResults({ runId, evaluatorVersion, rubricVersion, criterios }) {
  if (typeof runId !== 'string' || !/^[A-Z0-9][A-Z0-9.-]*-R[123]$/.test(runId)) {
    throw new Error(`run_id invalido: ${runId}`);
  }
  if (typeof evaluatorVersion !== 'string' || !/^[0-9]+\.[0-9]+(\.[0-9]+)?([-+][A-Za-z0-9.-]+)?$/.test(evaluatorVersion)) {
    throw new Error(`evaluator_version invalida: ${evaluatorVersion}`);
  }
  if (typeof rubricVersion !== 'string' || !/^[0-9]+\.[0-9]+$/.test(rubricVersion)) {
    throw new Error(`rubric_version invalida: ${rubricVersion}`);
  }
  if (!Array.isArray(criterios) || criterios.length !== 10) {
    throw new Error(`test-results exige dez criterios, recebeu ${criterios?.length ?? 0}`);
  }

  const ids = criterios.map((item) => item.id);
  if (new Set(ids).size !== 10) throw new Error('ids de criterio repetidos');
  for (const esperado of IDS_SITE) {
    if (!ids.includes(esperado)) throw new Error(`criterio ausente: ${esperado}`);
  }
  for (const item of criterios) {
    if (!Object.values(ESTADOS).includes(item.estado)) {
      throw new Error(`estado invalido em ${item.id}: ${item.estado}`);
    }
  }

  return {
    run_id: runId,
    evaluator_version: evaluatorVersion,
    rubric_version: rubricVersion,
    criterios,
  };
}

export function contarEstados(criterios) {
  const contagem = {
    PASS: 0,
    FAIL: 0,
    NAO_OBSERVADO: 0,
    ERRO_AVALIADOR: 0,
  };
  for (const item of criterios) contagem[item.estado] += 1;
  return contagem;
}

/** Saida diferente de zero apenas quando o instrumento falhou. */
export function codigoSaida(criterios) {
  return criterios.some((item) => item.estado === ESTADOS.ERRO_AVALIADOR) ? 1 : 0;
}
