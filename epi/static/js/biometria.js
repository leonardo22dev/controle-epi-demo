// Cliente da "ponte" de biometria — programinha local (ponte_biometria/) que
// roda no PC onde o leitor USB Control iD está plugado, escutando só em
// 127.0.0.1. O navegador não acessa hardware/SDK diretamente, então toda
// captura de digital passa por essa ponte via HTTP local.
//
// Cada PC que tem leitor plugado precisa da ponte instalada e rodando —
// PCs sem leitor simplesmente não têm essa opção (os botões abaixo avisam
// e caem no fluxo manual normal).
const PONTE_BIOMETRIA_URL = "http://127.0.0.1:8765";

async function ponteBiometriaDisponivel() {
  try {
    const resposta = await fetch(`${PONTE_BIOMETRIA_URL}/status`, { signal: AbortSignal.timeout(1500) });
    return resposta.ok;
  } catch (erro) {
    return false;
  }
}

function _erroDaPonte(mensagem, tipo) {
  const erro = new Error(mensagem);
  erro.tipo = tipo;
  return erro;
}

// Pede uma leitura de dedo à ponte. Retorna {template, quality} ou lança
// erro com .tipo ("sem_dedo" | "sem_leitor" | "cancelado" | "erro") pra
// quem chama decidir se é silencioso (ex.: polling) ou deve avisar o usuário.
async function capturarDigital() {
  let resposta;
  try {
    resposta = await fetch(`${PONTE_BIOMETRIA_URL}/capturar`, {
      method: "POST",
      signal: AbortSignal.timeout(45000),
    });
  } catch (erro) {
    throw _erroDaPonte(
      "Não foi possível falar com o leitor. Confirme que a ponte de biometria está instalada e rodando neste PC.",
      "sem_leitor"
    );
  }
  const dados = await resposta.json();
  if (!dados.ok) {
    throw _erroDaPonte(dados.erro || "Falha na leitura da digital.", dados.tipo || "erro");
  }
  return { template: dados.template, quality: dados.quality };
}

// Pede à ponte pra capturar um dedo e comparar contra uma lista de
// candidatos já cadastrados. candidatos: [{funcionario_id, template}, ...].
// Sempre retorna {funcionario_id, score} — funcionario_id vem null quando o
// dedo foi lido mas não bateu com ninguém acima do limiar (score ainda
// assim vem preenchido, útil pra calibrar). Lança erro com .tipo nos
// mesmos casos de capturarDigital.
async function identificarDigital(candidatos) {
  let resposta;
  try {
    resposta = await fetch(`${PONTE_BIOMETRIA_URL}/identificar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidatos: candidatos }),
      signal: AbortSignal.timeout(45000),
    });
  } catch (erro) {
    throw _erroDaPonte(
      "Não foi possível falar com o leitor. Confirme que a ponte de biometria está instalada e rodando neste PC.",
      "sem_leitor"
    );
  }
  const dados = await resposta.json();
  if (!dados.ok) {
    throw _erroDaPonte(dados.erro || "Falha na leitura da digital.", dados.tipo || "erro");
  }
  return { funcionario_id: dados.funcionario_id, score: dados.score };
}

// Tempo parado depois de QUALQUER leitura concluída (deu match ou não)
// antes de voltar a tentar. Sem isso, um dedo parado (ou ainda descendo)
// no leitor dispara captura atrás de captura sem parar assim que a
// anterior termina — "lê rápido demais" e cada uma dessas leituras
// atropeladas tende a sair com qualidade pior, o que também prejudica o
// reconhecimento. Dá tempo da pessoa ver o resultado na tela e tirar o dedo.
const PAUSA_APOS_LEITURA_MS = 3000;

// Fica chamando identificarDigital em loop (a própria chamada já bloqueia
// esperando um dedo, então isso é "o leitor sempre ouvindo", sem precisar
// de botão). Chama onIdentificado(resultado) quando bate com alguém,
// onSemMatch(score) quando leu um dedo que não bateu com ninguém, e ignora
// silenciosamente o caso normal de "ninguém encostou ainda" (tipo
// "sem_dedo" — não conta como leitura concluída, então não pausa). Erros de
// verdade (leitor desconectado etc.) chamam onErro(mensagem) e esperam um
// pouco antes de tentar de novo, pra não martelar a ponte. Retorna um
// controlador com .parar().
function identificarContinuamente(obterCandidatos, { onIdentificado, onSemMatch, onErro }) {
  let ativo = true;

  async function loop() {
    while (ativo) {
      try {
        const resultado = await identificarDigital(obterCandidatos());
        if (!ativo) return;
        if (resultado.funcionario_id) {
          onIdentificado(resultado);
        } else {
          onSemMatch(resultado.score);
        }
        await new Promise((resolve) => setTimeout(resolve, PAUSA_APOS_LEITURA_MS));
      } catch (erro) {
        if (!ativo) return;
        if (erro.tipo === "sem_dedo") continue;
        onErro(erro.message);
        await new Promise((resolve) => setTimeout(resolve, 3000));
      }
    }
  }

  loop();
  return { parar: () => { ativo = false; } };
}
