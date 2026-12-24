/**
 * O que a tela de Autenticação (AD) precisa manter. Usada por `check_dom` e
 * posta à prova por `check_trava_auth`.
 *
 * O LDAPS é o padrão; sem TLS só quando a pessoa escolhe na lista, e o
 * certificado do servidor nunca é ignorado.
 */
export function travaDaAutenticacao(fonte) {
  const interruptores = [...fonte.matchAll(/opcao\("(\w+)"/g)].map((m) => m[1]);
  return interruptores.join(",") === "ldap_ativo"
    && fonte.includes("cfg.ldap_tls === false && cfg.ldap_permitir_sem_tls === true")
    && fonte.includes('ldap_tls: transporte.value === "ldaps"')
    && fonte.includes('ldap_permitir_sem_tls: transporte.value === "ldap"')
    && fonte.includes("ldap_ignorar_certificado: false");
}
