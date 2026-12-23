# hiworks-chatgpt-mcp

ChatGPT에서 내 하이웍스 메일을 찾아 읽고, 답장을 쓰고, 예약해서 보내는 개인용 MCP 서버입니다.
하이웍스나 OpenAI의 공식 제품이 아닙니다.

```
ChatGPT 데스크톱 앱 · Codex ── 내 컴퓨터(이 서버) ── 하이웍스 POP3/SMTP
```

서버는 내 컴퓨터에서만 실행되고 인터넷에 포트를 열지 않습니다.

## 도구

| 도구 | 기능 |
|---|---|
| `search` | 최근 메일의 제목·보낸 사람·받는 사람 검색 |
| `list_mail` | 기간·보낸 사람·제목으로 목록 조회 |
| `fetch` | 메일 본문과 첨부파일 이름 읽기 |
| `list_sent` | 이 도구로 보낸 메일 목록 (아래 "보낸 메일 보기" 참고) |
| `sent_samples` `get_writing_style` `save_writing_style` | 예전에 보낸 메일에서 내 말투를 배우고 기억하기 |
| `send_mail` | 새 메일과 답장 보내기 |
| `schedule_mail` `list_scheduled` `cancel_scheduled` | 메일 예약, 예약 목록, 예약 취소 |

메일은 어느 주소로든 보낼 수 있고, **보내거나 예약할 때마다 ChatGPT가 승인을 요청합니다.**

## 연결하기 (ChatGPT 데스크톱 앱 · Codex)

**ChatGPT 데스크톱 앱**에서 왼쪽 위 메뉴를 **Codex**로 바꾸고, 입력창 위가 **이 컴퓨터**인지 확인한 뒤 이 문장을 붙여넣으세요. 저장소를 미리 내려받지 않아도 됩니다.

```text
https://github.com/yoonharryp1/hiworks-chatgpt-mcp 를 이 컴퓨터에 내려받고, 그 안의 AGENTS.md대로 하이웍스를 연결해줘.
```

이미 내려받았다면 앱에서 그 폴더를 열고 "하이웍스 연결해줘"라고만 해도 됩니다.

> [!IMPORTANT]
> ChatGPT 웹, 휴대폰, 앱의 일반 채팅에서는 연결되지 않습니다. 내 컴퓨터의 프로그램을 실행할 수 없기 때문입니다.
> OAuth, 워크스페이스 앱 등록, 서버 구축이 필요하다는 답이 나오면 Codex가 아닌 곳에서 물어본 것입니다. 이 방식에는 모두 필요 없습니다.

회사에서 여럿이 쓸 때도 **각자 자기 컴퓨터에서 자기 계정으로** 한 번씩 연결합니다. 비밀번호와 메일이 각자의 컴퓨터에서만 처리되어 다른 직원의 메일은 볼 수 없습니다.

GPT가 연결 프로그램을 직접 실행합니다. 이용자가 할 일은 세 가지입니다.

1. GPT의 실행 요청을 승인합니다.
2. 화면에 뜨는 **창**을 따라 하이웍스의 POP3/SMTP를 켜고, 메일 주소와 비밀번호를 넣습니다.
3. 앱을 완전히 종료했다가 다시 열고, 새 대화에서 "하이웍스 최근 메일 5개 보여줘"라고 말합니다.

비밀번호는 GPT 대화창이 아니라 **입력 창에만** 넣으세요. 접속이 확인되면 macOS 키체인이나 Windows 자격 증명 관리자에 저장됩니다.

### POP3/SMTP 켜기 (처음 한 번)

하이웍스는 처음에 외부 프로그램 접속이 꺼져 있습니다. 하이웍스 웹에서 **메일 > 메일 환경설정 > 기본 설정 > POP3/SMTP**를 열고 두 가지를 바꾼 뒤 저장하세요. [그림이 있는 공식 매뉴얼](https://customer.gabia.com/manual/hiworks/118/20763)도 있습니다.

| 항목 | 값 |
|---|---|
| POP3/SMTP 설정 | **사용 함** |
| 읽음 표시 | **POP3로 가져간 메일 읽지 않음 표시** (권장). 그대로 두면 ChatGPT가 가져간 메일이 읽은 메일로 바뀝니다. |

수신 대상은 기본이 최근 6개월입니다. `전체 메일`로 바꾸면 더 예전 메일도 보이지만, 하이웍스가 일주일 뒤 6개월로 되돌립니다. 바꿀 수 없다면 회사의 하이웍스 관리자에게 문의하세요.

ChatGPT의 [Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)나 [Computer Use](https://learn.chatgpt.com/docs/computer-use)를 쓸 수 있다면 이 문구를 붙여넣어 맡길 수도 있습니다.

```text
브라우저에서 하이웍스 웹메일을 열고, 메일 환경설정 > 기본 설정 > POP3/SMTP에서 POP3/SMTP 설정을 "사용 함"으로, 읽음 표시를 "POP3로 가져간 메일 읽지 않음 표시"로 바꾼 뒤 저장해줘. 로그인 화면이 나오면 멈추고 기다려. 로그인은 내가 직접 할게. 허용 국가나 다른 설정은 바꾸지 마.
```

### GPT 없이 직접 연결하기

- **Windows:** 내려받은 폴더의 `connect.cmd`를 더블클릭합니다.
- **macOS:** 터미널에 `sh `를 치고 `connect.command` 파일을 끌어다 놓은 뒤 Enter를 누릅니다.

필요한 것:

- Windows 10 이상 또는 macOS. **Python은 없어도 됩니다.** 처음 연결할 때 [전용 Python](https://github.com/astral-sh/python-build-standalone)(약 20MB)을 홈 폴더의 `.hiworks-chatgpt-mcp`에만 내려받고, 관리자 권한이나 기존 Python은 쓰지 않습니다.
- 하이웍스의 [POP3/SMTP 설정](#pop3smtp-켜기-처음-한-번). 2단계 인증을 쓴다면 메일 전용 비밀번호도 필요
- Codex를 쓸 수 있는 ChatGPT 계정

**`setup`은 한 번만 하면 되고, 계속 켜 둘 프로그램은 없습니다.** 서버는 ChatGPT 앱이 필요할 때 자동으로 실행합니다. 예약 메일을 쓸 때만 그 시간에 컴퓨터가 켜져 있어야 합니다.

연결하면 실행 파일을 홈 폴더의 `.hiworks-chatgpt-mcp`에 복사하므로 내려받은 폴더는 지워도 됩니다. 새 버전을 받았거나 비밀번호를 바꿨다면 다시 연결하세요.

## 내 말투로 쓰게 하기

연결한 뒤 이렇게 한마디만 하세요.

> 내 하이웍스 메일 말투 학습해줘

ChatGPT가 하이웍스의 보낸 메일함에서 최근 메일을 내려받고, 내가 쓴 글만 읽어 말투를 정리하고, 내 컴퓨터에 저장합니다. 이후 메일과 답장은 그 말투로 씁니다. "내 말투 보여줘", "더 짧게 쓰는 걸로 바꿔줘", "내 말투 지워줘"도 됩니다.

- 내려받기는 ChatGPT의 [Computer Use](https://learn.chatgpt.com/docs/computer-use)가 합니다. 미리 브라우저에서 하이웍스에 로그인해 두세요. 앱이 화면 조작을 허용할지 물으면 허용합니다.
- Computer Use를 쓸 수 없다면 직접 내려받은 뒤 같은 말을 하세요. **보낸 메일함**에서 20~30통을 고르고 **다른 작업 > 다운로드(PC 저장)**을 누르면 됩니다. 압축은 풀지 않아도 됩니다. ([공식 매뉴얼](https://customer.gabia.com/manual/hiworks/116/20903))
- 읽은 메일의 내용은 OpenAI로 전송됩니다. 민감한 메일은 빼고 싶다고 말하거나 직접 골라 내려받으세요. 끝나면 다운로드 폴더의 파일은 지워도 됩니다.
- 말투는 `.hiworks-chatgpt-mcp/writing-style.txt`에만 저장됩니다.

## 메일 보내기와 예약

이렇게 말하면 됩니다.

> 김 대리 메일에 "내일까지 회신드리겠습니다"라고 답장 써줘
>
> 이 메일은 내일 오전 9시에 보내줘
>
> 다운로드 폴더의 견적서.pdf 첨부해서 김 대리에게 보내줘
>
> 예약한 메일 보여줘 / 그 예약 취소해줘

- **예약 메일은 내 컴퓨터가 보냅니다.** 그 시간에 컴퓨터가 켜져 있고 로그인되어 있어야 합니다. ChatGPT 앱은 꺼져 있어도 됩니다. 잠자기 등으로 늦으면 3시간까지는 늦게라도 보내고, 더 지나면 보내지 않습니다.
- 이를 위해 1분마다 예약을 확인하는 작업이 macOS launchd나 Windows 작업 스케줄러에 등록됩니다.
- 첨부파일은 한 번에 10개, 합계 25MB까지 보냅니다. 홈 폴더 안의 보이는 파일만 되고, 숨김 폴더와 키 파일은 막습니다. 다른 드라이브의 폴더는 `setup --attach-from 폴더`로 허용합니다. 예약하면 그 시점의 파일을 복사해 두었다가 보낸 뒤 지웁니다.
- 숨은 참조는 지원하지 않습니다. 하이웍스의 임시 보관함과 예약함에는 나타나지 않습니다.

## 보낸 메일 보기

하이웍스는 외부 프로그램에 보낸 편지함을 제공하지 않습니다([공식 안내](https://customer.gabia.com/manual/hiworks/3460/20100)). 대신 이 도구로 보낸 메일은 사본이 내 받은 메일함에 자동으로 오고, `list_sent`로 찾을 수 있습니다. **하이웍스 웹이나 앱에서 직접 보낸 메일은 조회할 수 없습니다.**

## ChatGPT 웹에서 쓰기 (고급)

웹의 ChatGPT는 내 컴퓨터의 설정을 읽지 못하므로 OpenAI Secure MCP Tunnel이 필요합니다. 아래는 macOS 기준입니다.

- 사용자 지정 MCP 서버를 추가할 수 있는 ChatGPT 계정. 요금제와 관리자 설정에 따라 메뉴가 없을 수 있습니다.
- [OpenAI Platform의 터널](https://platform.openai.com/settings/organization/tunnels)과 Tunnels **Read + Use** 권한만 가진 API 키

아래의 `me@example.com`, 경로, 터널 ID는 자기 것으로 바꾸세요. 경로에는 공백이 없는 편이 안전합니다.

1. 비밀번호를 macOS 키체인에 저장합니다. 비밀번호는 화면에서 직접 입력합니다.

   ```bash
   python3 hiworks_mail_mcp.py login --user me@example.com
   ```

2. 접속을 확인합니다. 메일 수만 표시합니다.

   ```bash
   python3 hiworks_mail_mcp.py check --user me@example.com
   ```

3. OpenAI 터널 클라이언트를 설치합니다.

   ```bash
   brew install openai/tools/tunnel-client
   ```

4. 터널 API 키를 입력합니다(zsh 기준, 입력 내용은 화면과 명령 기록에 남지 않습니다).

   ```bash
   read -s "CONTROL_PLANE_API_KEY?API 키: " && export CONTROL_PLANE_API_KEY
   ```

5. 프로필을 만들고 점검한 뒤 실행합니다.

   ```bash
   tunnel-client init --sample sample_mcp_stdio_local --profile hiworks --tunnel-id tunnel_내터널ID --mcp-command "python3 /절대경로/hiworks_mail_mcp.py serve --user me@example.com"
   ```

   ```bash
   tunnel-client doctor --profile hiworks --explain
   ```

   ```bash
   tunnel-client run --profile hiworks
   ```

6. [ChatGPT Plugins](https://chatgpt.com/plugins)에서 **+ → Add custom MCP server**를 누르고, Connection은 **Tunnel**, 인증은 없음으로 선택합니다.

`tunnel-client run`이 켜져 있는 동안에만 ChatGPT가 메일을 조회할 수 있습니다. 예약 메일까지 쓰려면 먼저 위의 연결하기를 마쳐야 합니다. 발송 승인은 ChatGPT 웹의 설정을 따르므로, 읽기만 하려면 `serve` 뒤에 `--read-only`를 붙이세요.

## 보안

- 접속하는 메일 서버는 `pop3s.hiworks.com:995`와 `smtps.hiworks.com:465`로 고정되어 있고 TLS 인증서를 검증합니다.
- 어떤 도구도 비밀번호를 받거나 반환하지 않습니다.
- 메일을 삭제하는 명령이 없습니다. 메일 내용은 디스크에 저장하지 않습니다. 예외로 예약한 메일은 첨부파일과 함께 보낼 때까지 홈 폴더에 보관하고, 끝나면 본문과 첨부파일을 지웁니다.
- HTML 메일의 숨은 글과 보이지 않는 제어 문자를 가능한 범위에서 제거합니다.

알고 있어야 할 점:

- **조회한 메일 내용은 OpenAI로 전송됩니다.** 회사 메일이라면 사내 보안 규정을 먼저 확인하세요.
- **이 서버에는 사용자 구분이 없습니다.** 연결한 플러그인이나 터널을 다른 사람과 공유하면 그 사람도 내 메일을 읽을 수 있습니다. 워크스페이스에 게시하지 마세요.
- 메일 속 악성 지시문(프롬프트 인젝션)을 완전히 막을 수는 없습니다. 승인하기 전에 받는 사람과 내용, 첨부파일을 매번 확인하고 "항상 허용"은 쓰지 마세요. 읽기만 하려면 `setup --read-only`로 연결하세요.
- 저장한 비밀번호는 같은 컴퓨터 계정으로 실행되는 다른 프로그램도 읽을 수 있습니다.

## 한계

- POP3 방식이라 받은 메일함만 보입니다. 보낸 편지함과 다른 폴더는 조회할 수 없습니다.
- 최근 500통까지만 확인합니다. `--scan-limit`로 바꿀 수 있고, 결과의 `scanned`와 `total`로 확인 범위를 알 수 있습니다. 처음 조회는 40초에서 끊기며, 다시 조회하면 이어서 읽습니다.
- 검색은 본문을 포함하지 않으며, 받은 첨부파일은 이름만 보여 줍니다.

## 테스트

가짜 메일 서버로 실행하며 실제 계정에는 접속하지 않습니다. `openssl` 명령이 필요합니다.

```bash
python3 -m unittest discover -s tests
```

## 연결 해제

앱 등록, 저장된 비밀번호, 예약 작업을 지웁니다. 대기 중인 예약은 취소됩니다.

GPT에게 이 폴더에서 "하이웍스 연결 해제해줘"라고 하거나 직접 실행합니다.

macOS:

```bash
sh connect.command logout --user me@example.com
```

Windows:

```bash
connect.cmd logout --user me@example.com
```

그다음 홈 폴더의 `.hiworks-chatgpt-mcp`를 지우면 모두 삭제됩니다.

## 라이선스

[MIT](LICENSE)
