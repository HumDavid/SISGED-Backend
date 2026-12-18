"""Executa somente em um projeto Docker efêmero com chaves geradas para esta execução."""

import argparse
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

import httpx
import jwt

BASE = Path(__file__).resolve().parent
BACK = BASE.parent
URL = "http://127.0.0.1:55321"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web", action="store_true", help="Testar também o navegador com o Auth real")
    args = parser.parse_args()
    secret = secrets.token_hex(32)

    def token(role):
        return jwt.encode({"role": role, "iss": "supabase", "exp": int(time.time()) + 3600}, secret, algorithm="HS256")

    public, private = token("anon"), token("service_role")
    docker_env = dict(os.environ, TEST_DB_PASSWORD=secrets.token_hex(24), TEST_JWT_SECRET=secret,
                      TEST_PUBLIC=public, TEST_PRIVATE=private)
    project = "sisgedi-test-" + secrets.token_hex(5)

    def compose(*cmd, sql=None, capture=False):
        return subprocess.run(
            ["docker", "compose", "-p", project, "-f", str(BASE / "local/compose.yaml"), *cmd],
            env=docker_env, cwd=BACK, input=sql, encoding="utf-8", check=True,
            stdout=subprocess.PIPE if capture else None,
        ).stdout

    def psql(sql):
        return compose("exec", "-T", "db", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
                       "-U", "postgres", "-d", "postgres", sql=sql, capture=True).strip()

    def run_sql(file):
        print("SQL", file.name, flush=True)
        return psql(file.read_text(encoding="utf-8"))

    try:
        compose("up", "--wait", "db")
        psql(r"""
            \getenv senha POSTGRES_PASSWORD
            alter role authenticator password :'senha';
            alter role supabase_auth_admin password :'senha';
            alter default privileges in schema public revoke all on tables from anon, authenticated, service_role;
        """)
        for migration in sorted((BASE / "migrations").glob("*.sql")):
            run_sql(migration)
        run_sql(BASE / "seed.sql")
        result = run_sql(BASE / "verificar_estrutura.sql").splitlines()
        errors = [row for row in result if not row.endswith("|OK")]
        if errors or not result:
            raise RuntimeError(f"Falha no diagnóstico de estrutura: {errors}")
        print(f"{len(result)} verificações OK", flush=True)
        for file in sorted((BASE / "tests").glob("*.sql")):
            run_sql(file)

        compose("up", "--wait", "auth", "rest", "gateway")
        with httpx.Client(base_url=URL, trust_env=False, timeout=3, headers={"apikey": public}) as client:
            for _ in range(60):
                try:
                    if (client.get("/auth/v1/health").is_success
                            and client.get("/rest/v1/").is_success):
                        break
                except httpx.TransportError:
                    pass
                time.sleep(1)
            else:
                compose("ps")
                raise RuntimeError("Auth ou PostgREST indisponível na instância local.")

        env = dict(os.environ, SUPABASE_URL=URL, SUPABASE_KEY=private, SISGEDI_TEST_PUBLIC=public,
                   NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider",
                        "--tb=short", "tests/supabase_local.py"], cwd=BACK, env=env, check=True)
        if args.web:
            import shutil
            web = BACK.parents[1] / "front-zipado/sisged-app-front/sisged-web"
            env.update(E2E_PYTHON=sys.executable, VITE_SUPABASE_URL=URL, VITE_SUPABASE_ANON_KEY=public)
            subprocess.run([shutil.which("npm"), "run", "test:supabase"], cwd=web, env=env, check=True)
    finally:
        # Apenas o projeto de nome aleatório desta execução. Sem afetar stacks existentes.
        compose("down", "--volumes", "--timeout", "5")


if __name__ == "__main__":
    main()
