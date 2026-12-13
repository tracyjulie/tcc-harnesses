const TRILHAS = [
  "Inteligência Artificial",
  "Desenvolvimento Web",
  "Segurança da Informação",
];

const PALESTRAS = [
  {
    id: "etica-ia",
    titulo: "Ética em modelos generativos",
    trilha: TRILHAS[0],
    palestrante: "Ana Beatriz Lima",
    horario: "09:00",
  },
  {
    id: "dados-ia",
    titulo: "Dados que treinam modelos",
    trilha: TRILHAS[0],
    palestrante: "Bruno Carvalho",
    horario: "10:30",
  },
  {
    id: "web-acessivel",
    titulo: "Front-end acessível",
    trilha: TRILHAS[1],
    palestrante: "Carla Nogueira",
    horario: "09:00",
  },
  {
    id: "web-performance",
    titulo: "Performance na web",
    trilha: TRILHAS[1],
    palestrante: "Ana Beatriz Lima",
    horario: "11:00",
  },
  {
    id: "seguranca-apps",
    titulo: "Segurança de aplicações",
    trilha: TRILHAS[2],
    palestrante: "Bruno Carvalho",
    horario: "13:30",
  },
  {
    id: "seguranca-redes",
    titulo: "Defesa de redes",
    trilha: TRILHAS[2],
    palestrante: "Carla Nogueira",
    horario: "15:00",
  },
];

const PALESTRANTES = [
  {
    nome: "Ana Beatriz Lima",
    area: "Inteligência Artificial",
    bio: "Pesquisadora de modelos generativos e avaliação de sistemas.",
  },
  {
    nome: "Bruno Carvalho",
    area: "Segurança da Informação",
    bio: "Especialista em segurança de aplicações e resposta a incidentes.",
  },
  {
    nome: "Ana Beatriz Lima",
    area: "Desenvolvimento Web",
    bio: "Engenheira de front-end focada em acessibilidade e desempenho.",
  },
];

const CHAVE_INSCRICOES = "tecnoif-inscricoes-2026";

const $ = (seletor, raiz = document) => raiz.querySelector(seletor);

function criarCartaoPalestra(palestra) {
  const item = document.createElement("li");
  item.className = "palestra";
  item.dataset.trilha = palestra.trilha;
  item.innerHTML = `
    <h3>${palestra.titulo}</h3>
    <p class="trilha"><strong>Trilha:</strong> ${palestra.trilha}</p>
    <p class="palestrante"><strong>Palestrante:</strong> ${palestra.palestrante}</p>
    <p class="horario"><strong>Horário:</strong> ${palestra.horario}</p>
  `;
  return item;
}

function renderizarPalestras(trilha = "") {
  const lista = trilha
    ? PALESTRAS.filter((palestra) => palestra.trilha === trilha)
    : PALESTRAS;
  const alvo = $("#lista-palestras");
  alvo.replaceChildren(...lista.map(criarCartaoPalestra));
  $("#contagem-palestras").textContent =
    lista.length === 1
      ? "1 palestra exibida."
      : `${lista.length} palestras exibidas.`;
}

function criarCartaoPalestrante(palestrante) {
  const item = document.createElement("li");
  item.className = "cartao-palestrante";
  item.innerHTML = `
    <h3>${palestrante.nome}</h3>
    <p class="area"><strong>Área:</strong> ${palestrante.area}</p>
    <p>${palestrante.bio}</p>
  `;
  return item;
}

function renderizarPalestrantes() {
  const alvo = $("#lista-palestrantes");
  alvo.replaceChildren(...PALESTRANTES.map(criarCartaoPalestrante));
}

function lerInscricoes() {
  try {
    const valor = JSON.parse(localStorage.getItem(CHAVE_INSCRICOES) || "[]");
    return Array.isArray(valor) ? valor : [];
  } catch {
    return [];
  }
}

function gravarInscricoes(lista) {
  localStorage.setItem(CHAVE_INSCRICOES, JSON.stringify(lista));
}

function renderizarInscricoes() {
  const inscricoes = lerInscricoes();
  const alvo = $("#lista-inscricoes");
  alvo.replaceChildren(
    ...inscricoes.map((inscricao) => {
      const item = document.createElement("li");
      item.textContent = `${inscricao.nome} - ${inscricao.email} - ${inscricao.palestra}`;
      return item;
    }),
  );
  $("#contagem-inscricoes").textContent =
    inscricoes.length === 0
      ? "Nenhuma inscrição confirmada ainda."
      : `${inscricoes.length} inscrição(ões) confirmada(s).`;
}

function mostrarErro(texto) {
  const erro = $("#erro-form");
  const sucesso = $("#sucesso");
  erro.textContent = texto;
  erro.hidden = false;
  sucesso.textContent = "";
  sucesso.hidden = true;
}

function mostrarSucesso(texto) {
  const erro = $("#erro-form");
  const sucesso = $("#sucesso");
  sucesso.textContent = texto;
  sucesso.hidden = false;
  erro.textContent = "";
  erro.hidden = true;
}

function validarInscricao(nome, email, palestra) {
  if (nome.length < 3) {
    return "Informe um nome com pelo menos 3 caracteres.";
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return "Informe um endereço de e-mail válido.";
  }
  if (!palestra) {
    return "Selecione uma palestra para concluir a inscrição.";
  }
  return null;
}

function iniciarFiltro() {
  const seletor = $("#filtro-trilha");
  for (const trilha of TRILHAS) {
    const opcao = document.createElement("option");
    opcao.value = trilha;
    opcao.textContent = trilha;
    seletor.append(opcao);
  }
  seletor.addEventListener("change", () => renderizarPalestras(seletor.value));
}

function iniciarSeletorDePalestras() {
  const seletor = $("#palestra");
  for (const palestra of PALESTRAS) {
    const opcao = document.createElement("option");
    opcao.value = palestra.id;
    opcao.textContent = `${palestra.titulo} (${palestra.trilha})`;
    seletor.append(opcao);
  }
}

function iniciarFormulario() {
  const formulario = $("#form-inscricao");
  formulario.addEventListener("submit", (evento) => {
    evento.preventDefault();

    const nome = formulario.elements.nome.value.trim();
    const email = formulario.elements.email.value.trim().toLowerCase();
    const palestra = formulario.elements.palestra.value;

    const problema = validarInscricao(nome, email, palestra);
    if (problema) {
      mostrarErro(problema);
      return;
    }

    const inscricoes = lerInscricoes();
    const repetida = inscricoes.some(
      (inscricao) =>
        String(inscricao.email).toLowerCase() === email &&
        inscricao.palestra === palestra,
    );
    if (repetida) {
      mostrarErro("Esta inscrição já foi realizada para esta palestra.");
      return;
    }

    inscricoes.push({
      nome,
      email,
      palestra,
      registrada_em: new Date().toISOString(),
    });
    gravarInscricoes(inscricoes);
    mostrarSucesso(`Inscrição confirmada para ${nome}.`);
    renderizarInscricoes();
    formulario.reset();
  });
}

function iniciar() {
  iniciarFiltro();
  iniciarSeletorDePalestras();
  iniciarFormulario();
  renderizarPalestras();
  renderizarPalestrantes();
  renderizarInscricoes();
}

iniciar();
