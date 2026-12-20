#!/usr/bin/env bash
# 이야기가 있는 스톡 — OVHCloud 호스트 읽기 전용 사전 점검(STOCK-03A).
#
# 웹 컨테이너 안의 '시스템 진단' 화면으로 볼 수 없는 호스트 전체 자원·컨테이너 상태를 운영자가 서버에서 직접 확인한다.
#
# 읽기만 한다. 아래 일은 하지 않는다.
#   - 패키지 설치, 서비스·컨테이너 시작/중지/재시작, DB 변경, 파일 삭제
#   - 환경변수 전체 출력, docker inspect / docker compose config(환경변수·비밀값이 섞임) 출력
#   - 인증정보 출력, 결과를 외부 서버로 전송
# 확인할 수 없는 항목(명령 없음·권한 없음)은 '미확인'으로 적는다.
#
# 사용:
#   bash deploy/diag/host-precheck.sh                 # 화면에 출력
#   bash deploy/diag/host-precheck.sh -o precheck.txt # 파일로도 저장(같은 내용을 화면에도 출력)
# 선택 환경변수(값이 아니라 이름만 쓰임):
#   PRECHECK_COMPOSE_DIR  docker-compose.yml 이 있는 폴더(서비스 이름 목록만 읽음, 기본: 현재 폴더)
#   PRECHECK_WEB          웹 컨테이너 이름(기본 story-stock) — 백업 파일 개수만 셀 때 사용
set -u
OUT=""
if [ "${1:-}" = "-o" ] && [ -n "${2:-}" ]; then OUT="$2"; fi
COMPOSE_DIR="${PRECHECK_COMPOSE_DIR:-.}"
WEB="${PRECHECK_WEB:-story-stock}"

run() {
  # 결과에서 흔한 비밀값 모양(KEY=..., password=..., token=...)을 가린다(안전망).
  sed -E 's/((KEY|SECRET|TOKEN|PASSWORD|PASSWD|PWD|DSN)[A-Za-z_]*[=:][[:space:]]*)[^[:space:]]+/\1(가림)/Ig'
}
has() { command -v "$1" >/dev/null 2>&1; }
sec() { printf '\n## %s\n\n' "$1"; }
unk() { printf -- '- %s: 미확인(%s)\n' "$1" "$2"; }

main() {
  printf '# 이야기가 있는 스톡 호스트 사전 점검\n\n'
  printf -- '- 점검 시각: %s\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')"
  printf -- '- 읽기 전용. 비밀값·환경변수 값은 출력하지 않음\n'

  sec "1. 운영체제"
  if [ -r /etc/os-release ]; then . /etc/os-release; printf -- '- OS: %s\n' "${PRETTY_NAME:-미확인}"; else unk "OS" "/etc/os-release 없음"; fi
  printf -- '- 커널: %s\n' "$(uname -r 2>/dev/null || echo 미확인)"
  printf -- '- 가동: %s\n' "$(uptime -p 2>/dev/null || uptime 2>/dev/null || echo 미확인)"
  printf -- '- 시간대: %s\n' "$( (timedatectl show -p Timezone --value 2>/dev/null) || date +%Z)"

  sec "2. CPU·메모리(호스트 전체)"
  printf -- '- CPU 수: %s\n' "$(nproc 2>/dev/null || echo 미확인)"
  if [ -r /proc/cpuinfo ]; then printf -- '- CPU 모델: %s\n' "$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2- | sed 's/^ *//')"; fi
  printf -- '- 부하(1·5·15분): %s\n' "$(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null || echo 미확인)"
  if has free; then printf '\n```\n'; free -h; printf '```\n'; else unk "메모리" "free 명령 없음"; fi

  sec "3. 디스크(호스트 전체)"
  if has df; then printf '```\n'; df -hT -x tmpfs -x devtmpfs -x overlay -x squashfs 2>/dev/null || df -h; printf '```\n'; else unk "디스크" "df 없음"; fi

  sec "4. Docker"
  if ! has docker; then unk "Docker" "docker 명령 없음"; return; fi
  if ! docker info >/dev/null 2>&1; then unk "Docker" "권한 없음(sudo 로 다시 실행하거나 docker 그룹 필요)"; return; fi
  printf -- '- Docker 버전: %s\n' "$(docker version --format '{{.Server.Version}}' 2>/dev/null || echo 미확인)"
  printf -- '- Compose: %s\n' "$(docker compose version --short 2>/dev/null || echo 미확인)"
  printf -- '- Docker 데이터 위치의 디스크: %s\n' "$(df -h "$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)" 2>/dev/null | awk 'NR==2{print $2" 중 "$3" 사용, "$4" 남음("$5")"}' || echo 미확인)"

  printf '\n### 실행 중·정지 컨테이너\n\n```\n'
  docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.RunningFor}}' 2>/dev/null
  printf '```\n'

  printf '\n### 컨테이너별 자원(한 번 측정)\n\n```\n'
  docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.BlockIO}}' 2>/dev/null || echo "미확인"
  printf '```\n'

  printf '\n### Docker 저장 공간\n\n```\n'
  docker system df 2>/dev/null || echo "미확인"
  printf '```\n'

  printf '\n### 볼륨 목록(이름만)\n\n```\n'
  docker volume ls --format '{{.Name}}' 2>/dev/null || echo "미확인"
  printf '```\n'

  sec "5. DB 서비스"
  pg=$(docker ps -a --format '{{.Names}} {{.Image}}' 2>/dev/null | grep -i -E 'postgres|postgis|timescale' || true)
  my=$(docker ps -a --format '{{.Names}} {{.Image}}' 2>/dev/null | grep -i -E 'mysql|mariadb' || true)
  if [ -n "$pg" ]; then printf -- '- PostgreSQL 컨테이너: 있음\n```\n%s\n```\n' "$pg"; else printf -- '- PostgreSQL 컨테이너: 없음(실행·정지 모두 없음)\n'; fi
  if [ -n "$my" ]; then printf -- '- MySQL/MariaDB 컨테이너: 있음\n```\n%s\n```\n' "$my"; else printf -- '- MySQL/MariaDB 컨테이너: 없음(NAS MySQL 은 호스트 밖)\n'; fi
  if has systemctl; then
    for s in postgresql mysql mariadb; do
      st=$(systemctl is-active "$s" 2>/dev/null || true)
      [ -n "$st" ] && [ "$st" != "inactive" ] && [ "$st" != "unknown" ] && printf -- '- 호스트 서비스 %s: %s\n' "$s" "$st"
    done
  fi
  printf -- '- 이야기가 있는 스톡 운영 DB: SQLite(앱 자료 볼륨 안 stockapp.db 등). 웹 화면 데이터 관리 > 시스템 진단에서 확인\n'

  sec "6. Compose 서비스(이름만)"
  if [ -f "$COMPOSE_DIR/docker-compose.yml" ] || [ -f "$COMPOSE_DIR/compose.yml" ] || [ -f "$COMPOSE_DIR/docker-compose.yaml" ]; then
    printf '```\n'; (cd "$COMPOSE_DIR" && docker compose config --services 2>/dev/null) || echo "미확인"; printf '```\n'
    printf -- '- 주의: 전체 설정(docker compose config)은 환경변수 값이 나오므로 출력하지 않음\n'
  else
    unk "Compose 파일" "PRECHECK_COMPOSE_DIR 에 compose 파일 없음"
  fi

  sec "7. 백업 흔적"
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$WEB"; then
    n=$(docker exec "$WEB" sh -c 'ls -1 "${STOCKAPP_DATA_DIR:-/data/stockapp}/backups" 2>/dev/null | grep -c "\.db$"' 2>/dev/null || echo "미확인")
    last=$(docker exec "$WEB" sh -c 'ls -1t "${STOCKAPP_DATA_DIR:-/data/stockapp}/backups" 2>/dev/null | grep "\.db$" | head -1' 2>/dev/null || true)
    printf -- '- 앱 백업 파일 수(%s 컨테이너 backups 폴더): %s\n' "$WEB" "${n:-0}"
    printf -- '- 가장 최근 백업 파일 이름: %s\n' "${last:-없음}"
  else
    unk "앱 백업" "웹 컨테이너($WEB) 실행 중 아님 — PRECHECK_WEB 로 이름 지정"
  fi
  if has crontab; then
    c=$(crontab -l 2>/dev/null | grep -v '^#' | grep -c -i -E 'backup|dump|rsync|restic|borg' || true)
    printf -- '- 이 계정 crontab 의 백업 관련 줄 수: %s (내용은 출력하지 않음)\n' "${c:-0}"
  else
    unk "crontab" "명령 없음"
  fi
  printf -- '- n8n 의 backup 작업 실행 기록은 웹 화면 시스템 진단 > 수집기·워커 > 내부 작업 표에서 확인\n'
  printf '\n(끝)\n'
}

if [ -n "$OUT" ]; then main 2>&1 | run | tee "$OUT"; else main 2>&1 | run; fi
