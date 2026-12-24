// Prova que a trava da tela de Autenticação detecta a quebra.
// (Sem isso, um teste que nunca falha é pior do que teste nenhum.)
import fs from "node:fs";
import { travaDaAutenticacao } from "./trava_auth.mjs";

const real = fs.readFileSync(new URL("../frontend/js/views/admin_auth.js", import.meta.url), "utf8");
const quebras = {
  "interruptor sem a linha padronizada": real.replace(/opcao\(/g, "opcaoXX("),
  "certificado do AD ignorado": real.replace("ldap_ignorar_certificado: false", "ldap_ignorar_certificado: true"),
  "sem TLS sem a pessoa escolher": real.replace(/ldap_permitir_sem_tls: transporte[^,]*,/, "ldap_permitir_sem_tls: true,"),
  "LDAPS deixa de ser o padrão": real.replace("ldap_tls === false && cfg.", "ldap_tls !== true || cfg."),
};

let falhou = !travaDaAutenticacao(real);
console.log(`  ${falhou ? "FALHA" : "OK   "} aceita o código atual`);
for (const [nome, fonte] of Object.entries(quebras)) {
  const pegou = fonte !== real && !travaDaAutenticacao(fonte);
  console.log(`  ${pegou ? "OK   " : "FALHA"} reprova: ${nome}`);
  falhou ||= !pegou;
}
if (falhou) {
  console.log("\nTRAVA INUTIL - ela nao distingue codigo certo de quebrado");
  process.exit(1);
}
console.log("\nTrava OK: aceita o codigo correto e reprova o quebrado");
