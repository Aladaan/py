import flet as ft
import random
import socket
import threading
import json
import urllib.request
import urllib.error
import http.client
import ssl
import time
import asyncio

FIREBASE_API_KEY = "AIzaSyBsp5t1O-vPKUHzx3rbxdvwTG3Q1xOjrQA"
PROJECT_ID = "x-ogame-64132"
SSL_CTX = ssl._create_unverified_context()
_P = "https://"
_G = "googleapis" + ".com"
AUTH_URL = f"{_P}identitytoolkit.{_G}/v1/accounts"


class FastFirebaseClient:
    def __init__(self, project_id, ssl_ctx):
        self.project_id = project_id
        self.ssl_ctx = ssl_ctx
        self.fs_host = "firestore." + _G
        self.fs_conn = None
        self.lock = threading.Lock()

    def _get_conn(self):
        if self.fs_conn is None:
            self.fs_conn = http.client.HTTPSConnection(
                self.fs_host, context=self.ssl_ctx, timeout=3
            )
        return self.fs_conn

    def req(self, path, method="GET", body=None, token=None):
        full_path = f"/v1/projects/{self.project_id}/databases/(default)/documents/{path}"
        headers = {"Connection": "keep-alive"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode("utf-8")
        with self.lock:
            for _ in range(2):
                try:
                    conn = self._get_conn()
                    conn.request(method, full_path, body=payload, headers=headers)
                    resp = conn.getresponse()
                    data = resp.read().decode("utf-8")
                    return json.loads(data) if data else {}
                except Exception:
                    self.fs_conn = None
        return {}


WIN_PATTERNS = [
    (0, 1, 2), (3, 4, 5), (6, 7, 8),
    (0, 3, 6), (1, 4, 7), (2, 5, 8),
    (0, 4, 8), (2, 4, 6)
]


def check_winner(b):
    for a, b_idx, c in WIN_PATTERNS:
        if b[a] == b[b_idx] == b[c] != "":
            return b[a], (a, b_idx, c)
    if "" not in b:
        return "Draw", None
    return None, None


def minimax(b, is_max):
    winner, _ = check_winner(b)
    if winner == "O":
        return 10
    if winner == "X":
        return -10
    if winner == "Draw":
        return 0
    best = -100 if is_max else 100
    for i in range(9):
        if b[i] == "":
            b[i] = "O" if is_max else "X"
            score = minimax(b, not is_max)
            b[i] = ""
            best = max(score, best) if is_max else min(score, best)
    return best


def get_computer_move(board, difficulty):
    empty = [i for i, val in enumerate(board) if val == ""]
    if not empty:
        return None
    if difficulty == "EASY":
        return random.choice(empty)
    if difficulty == "MEDIUM" and random.random() < 0.5:
        return random.choice(empty)
    if difficulty == "IMPOSSIBLE":
        best_score, best_move = -100, None
        for idx in empty:
            board[idx] = "O"
            score = minimax(board, False)
            board[idx] = ""
            if score > best_score:
                best_score, best_move = score, idx
        return best_move
    for sym in ("O", "X"):
        for idx in empty:
            board[idx] = sym
            if check_winner(board)[0] == sym:
                board[idx] = ""
                return idx
            board[idx] = ""
    return 4 if 4 in empty else random.choice(empty)
def main(page: ft.Page):
    page.title = "X O PRO"
    page.rtl = True
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#090d16"
    page.window_width = 410
    page.window_height = 840
    page.scroll = ft.ScrollMode.AUTO
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.padding = 15

    fb_game = FastFirebaseClient(PROJECT_ID, SSL_CTX)
    fb_misc = FastFirebaseClient(PROJECT_ID, SSL_CTX)

    user = {"uid": None, "token": None, "email": "", "name": "لاعب", "password": ""}
    state = {
        "mode": "AI",
        "diff": "HARD",
        "turn": "X",
        "me": "X",
        "board": [""] * 9,
        "over": False,
        "sx": 0,
        "so": 0,
        "sd": 0,
        "lan": None,
        "room": "",
        "polling": False,
        "sending": False,
        "seen_msgs": set(),
        "is_signup": False
    }

    def fb_auth(endpoint, email, password):
        url = f"{AUTH_URL}:{endpoint}?key={FIREBASE_API_KEY}"
        payload = json.dumps({
            "email": email,
            "password": password,
            "returnSecureToken": True
        }).encode("utf-8")
        req = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=6, context=SSL_CTX) as resp:
                return json.loads(resp.read().decode()), None
        except urllib.error.HTTPError as e:
            msg = json.loads(e.read().decode()).get("error", {}).get("message", "خطأ في البيانات")
            if "INVALID_LOGIN_CREDENTIALS" in msg or "INVALID_PASSWORD" in msg:
                msg = "البريد الإلكتروني أو كلمة المرور غير صحيحة"
            elif "EMAIL_EXISTS" in msg:
                msg = "هذا البريد مسجل بالفعل"
            elif "WEAK_PASSWORD" in msg:
                msg = "كلمة المرور يجب أن تكون 6 أحرف على الأقل"
            return None, msg
        except Exception as ex:
            return None, f"مشكلة اتصال: {ex}"

    def save_scores():
        if not user["uid"] or not user["token"]:
            return
        fb_misc.req(f"users/{user['uid']}", "PATCH", {
            "fields": {
                "name": {"stringValue": user["name"]},
                "email": {"stringValue": user["email"]},
                "password": {"stringValue": user["password"]},
                "score_x": {"integerValue": str(state["sx"])},
                "score_o": {"integerValue": str(state["so"])},
                "score_draw": {"integerValue": str(state["sd"])}
            }
        }, token=user["token"])

    def load_scores():
        if not user["uid"] or not user["token"]:
            return
        data = fb_misc.req(f"users/{user['uid']}", "GET", token=user["token"])
        f = data.get("fields", {})
        if f:
            if f.get("name", {}).get("stringValue"):
                user["name"] = f["name"]["stringValue"]
            state["sx"] = int(f.get("score_x", {}).get("integerValue", 0))
            state["so"] = int(f.get("score_o", {}).get("integerValue", 0))
            state["sd"] = int(f.get("score_draw", {}).get("integerValue", 0))
        else:
            save_scores()

    def enter_game_ui():
        p_label.value = f"{user['name']} (X)"
        sx_txt.value, so_txt.value, sd_txt.value = str(state["sx"]), str(state["so"]), str(state["sd"])
        login_view.visible = False
        game_view.visible = True
        game_view.opacity = 1.0
        game_view.offset = ft.Offset(0, 0)
        page.update()

    auth_err = ft.Text("", color="#f43f5e", size=12, text_align=ft.TextAlign.CENTER)
    auth_spin = ft.ProgressRing(visible=False, width=22, height=22, color="#38bdf8")
    name_in = ft.TextField(label="اسم اللاعب", width=270, bgcolor="#090d16", border_radius=12, visible=False)
    email_in = ft.TextField(label="البريد الإلكتروني", width=270, bgcolor="#090d16", border_radius=12)
    pass_in = ft.TextField(
        label="كلمة المرور (6 أحرف على الأقل)",
        password=True,
        can_reveal_password=True,
        width=270,
        bgcolor="#090d16",
        border_radius=12
    )

    def toggle_signup(e):
        state["is_signup"] = not state["is_signup"]
        name_in.visible = state["is_signup"]
        login_btn.content = "إنشاء حساب جديد" if state["is_signup"] else "تسجيل الدخول"
        toggle_btn.content = "لديك حساب؟ سجل دخول" if state["is_signup"] else "ليس لديك حساب؟ أنشئ حساباً"
        auth_err.value = ""
        login_view.update()

    async def submit_login(e):
        em, pw = email_in.value.strip(), pass_in.value.strip()
        if not em or not pw:
            auth_err.value = "أدخل البريد الإلكتروني وكلمة المرور"
            login_view.update()
            return
        auth_spin.visible, login_btn.disabled, auth_err.value = True, True, ""
        login_view.update()
        loop = asyncio.get_running_loop()
        res, err = await loop.run_in_executor(
            None, fb_auth, "signUp" if state["is_signup"] else "signInWithPassword", em, pw
        )
        auth_spin.visible, login_btn.disabled = False, False
        if err:
            auth_err.value = err
            login_view.update()
            return
        user["uid"], user["token"], user["email"], user["password"] = res["localId"], res["idToken"], em, pw
        if state["is_signup"] and name_in.value.strip():
            user["name"] = name_in.value.strip()
            await loop.run_in_executor(None, save_scores)
        else:
            user["name"] = em.split("@")[0]
            await loop.run_in_executor(None, load_scores)
        enter_game_ui()

    def play_guest(e):
        user["uid"] = user["token"] = None
        user["name"] = "زائر"
        state.update({"sx": 0, "so": 0, "sd": 0})
        enter_game_ui()

    login_btn = ft.Button(
        "تسجيل الدخول", width=270, height=44, bgcolor="#38bdf8", color="#090d16", on_click=submit_login
    )
    guest_btn = ft.OutlinedButton("اللعب كزائر (بدون حساب)", width=270, on_click=play_guest)
    toggle_btn = ft.TextButton("ليس لديك حساب؟ أنشئ حساباً", on_click=toggle_signup)

    login_view = ft.Container(
        padding=22,
        margin=ft.Margin.only(top=35),
        bgcolor="#131b2e",
        border=ft.Border.all(1, "#334155"),
        border_radius=20,
        width=320,
        content=ft.Column([
            ft.Icon(ft.Icons.SPORTS_ESPORTS, color="#38bdf8", size=48),
            ft.Text("X O PRO", size=24, weight="bold", color="white"),
            ft.Text("سجل الدخول لحفظ نقاطك واللعب أونلاين", size=12, color="#94a3b8"),
            name_in,
            email_in,
            pass_in,
            auth_err,
            auth_spin,
            login_btn,
            ft.Divider(color="#334155"),
            guest_btn,
            toggle_btn
        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10)
    )
    sx_txt = ft.Text("0", size=22, weight="bold", color="#38bdf8")
    so_txt = ft.Text("0", size=22, weight="bold", color="#f43f5e")
    sd_txt = ft.Text("0", size=22, weight="bold", color="#fbbf24")
    p_label = ft.Text("أنت (X)", size=12, color="#94a3b8")
    o_label = ft.Text("الكمبيوتر (O)", size=12, color="#94a3b8")
    net_txt = ft.Text("", size=12, color="#c084fc", text_align=ft.TextAlign.CENTER)

    status_badge = ft.Container(
        bgcolor="#131b2e",
        border=ft.Border.all(1, "#38bdf8"),
        border_radius=20,
        padding=ft.Padding.symmetric(horizontal=20, vertical=6),
        animate=ft.Animation(100, ft.AnimationCurve.EASE_OUT),
        content=ft.Text("دورك (X)", size=16, weight="bold", color="#38bdf8")
    )

    def set_status(txt, col):
        status_badge.content.value = txt
        status_badge.content.color = col
        status_badge.border = ft.Border.all(1, col)

    buttons = []

    def style_cell(i, sym):
        buttons[i].content.value = sym
        if sym in ("X", "O"):
            col = "#38bdf8" if sym == "X" else "#f43f5e"
            buttons[i].content.color = col
            buttons[i].content.scale = 1.0
            buttons[i].border = ft.Border.all(1.5, col)
        else:
            buttons[i].content.scale = 0.0
            buttons[i].bgcolor = "#131b2e"
            buttons[i].scale = 1.0
            buttons[i].border = ft.Border.all(1, "#1e293b")

    def on_win(winner, pattern):
        if state["over"]:
            return
        state["over"] = True
        if pattern:
            for idx in pattern:
                buttons[idx].bgcolor = "#064e3b"
                buttons[idx].border = ft.Border.all(2, "#10b981")
                buttons[idx].scale = 1.06

        is_net = state["mode"] in ("ONLINE", "LAN")

        if winner == "Draw":
            state["sd"] += 1
            sd_txt.value = str(state["sd"])
            set_status("تعادل! 🤝", "#fbbf24")
            threading.Thread(target=save_scores, daemon=True).start()
        elif winner == "X":
            state["sx"] += 1
            sx_txt.value = str(state["sx"])
            set_status("مبروك! اللاعب X فاز 🎉", "#4ade80")
            if not is_net or state["me"] == "X":
                threading.Thread(target=save_scores, daemon=True).start()
        else:
            state["so"] += 1
            so_txt.value = str(state["so"])
            set_status("اللاعب O فاز! 🎉", "#f43f5e")
            if not is_net or state["me"] == "O":
                threading.Thread(target=save_scores, daemon=True).start()

        scoreboard.update()

    chat_list = ft.Column(spacing=5, scroll=ft.ScrollMode.AUTO, height=95)
    chat_in = ft.TextField(
        hint_text="اكتب رسالة...", expand=True, height=38, text_size=13, bgcolor="#090d16", border_radius=10
    )

    def add_bubble(name, sym, txt):
        me = (sym == state["me"])
        chat_list.controls.append(ft.Row(
            alignment=ft.MainAxisAlignment.START if me else ft.MainAxisAlignment.END,
            controls=[ft.Container(
                bgcolor="#0284c7" if me else "#1e293b",
                padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                border_radius=10,
                content=ft.Text(f"{name}: {txt}", size=12, color="white")
            )]
        ))

    def send_msg(e):
        txt = chat_in.value.strip()
        if not txt:
            return
        chat_in.value = ""
        chat_in.update()
        if state["mode"] == "LAN" and state["lan"]:
            try:
                state["lan"].send(json.dumps({"type": "CHAT", "sender": state["me"], "text": txt}).encode())
                add_bubble(user["name"], state["me"], txt)
                chat_list.update()
            except Exception:
                pass
        elif state["mode"] == "ONLINE" and state["room"]:
            threading.Thread(target=lambda: fb_misc.req(f"rooms/{state['room']}/messages", "POST", {
                "fields": {
                    "name": {"stringValue": user["name"]},
                    "symbol": {"stringValue": state["me"]},
                    "text": {"stringValue": txt},
                    "ts": {"integerValue": str(int(time.time() * 1000))}
                }
            }, token=user["token"]), daemon=True).start()

    chat_in.on_submit = send_msg
    chat_box = ft.Container(
        visible=False,
        bgcolor="#131b2e",
        border=ft.Border.all(1, "#334155"),
        border_radius=16,
        padding=8,
        width=320,
        content=ft.Column([
            chat_list,
            ft.Row([chat_in, ft.IconButton(ft.Icons.SEND, icon_color="#38bdf8", on_click=send_msg)])
        ], spacing=5)
    )
    def poll_room():
        last_turn, last_net, tick = "", "", 0
        while state["polling"] and state["mode"] == "ONLINE" and state["room"]:
            if state["sending"]:
                time.sleep(0.1)
                continue
            try:
                data = fb_game.req(f"rooms/{state['room']}", "GET", token=user["token"])
                if state["sending"]:
                    continue
                f = data.get("fields", {})
                if f:
                    px = f.get("player_x", {}).get("stringValue", "X")
                    po = f.get("player_o", {}).get("stringValue", "في الانتظار...")
                    new_net = f"غرفة {state['room']} | X: {px} vs O: {po}"
                    if new_net != last_net:
                        last_net = net_txt.value = new_net
                        net_txt.update()
                    vals = f.get("board", {}).get("arrayValue", {}).get("values", [])
                    rem_b = [v.get("stringValue", "") for v in vals] if len(vals) == 9 else [""] * 9
                    rem_turn = f.get("turn", {}).get("stringValue", "X")
                    if rem_b != state["board"] or rem_turn != last_turn:
                        last_turn = rem_turn
                        if rem_b == [""] * 9 and any(c != "" for c in state["board"]):
                            state["over"] = False
                        state["board"] = rem_b
                        for i in range(9):
                            style_cell(i, state["board"][i])
                        state["turn"] = rem_turn
                        w, p = check_winner(state["board"])
                        if w:
                            on_win(w, p)
                        else:
                            is_my_turn = (state["turn"] == state["me"])
                            set_status(
                                f"دورك ({state['me']})" if is_my_turn else f"انتظر ({state['turn']})...",
                                "#38bdf8" if is_my_turn else "#94a3b8"
                            )
                        grid.update()
                        status_badge.update()

                tick += 1
                if tick % 3 == 0:
                    docs = fb_misc.req(f"rooms/{state['room']}/messages", "GET", token=user["token"]).get("documents", [])
                    if len(docs) > len(state["seen_msgs"]):
                        docs.sort(key=lambda d: int(d.get("fields", {}).get("ts", {}).get("integerValue", 0)))
                        for d in docs:
                            if d["name"] not in state["seen_msgs"]:
                                state["seen_msgs"].add(d["name"])
                                mf = d.get("fields", {})
                                add_bubble(
                                    mf.get("name", {}).get("stringValue", ""),
                                    mf.get("symbol", {}).get("stringValue", "X"),
                                    mf.get("text", {}).get("stringValue", "")
                                )
                        chat_list.update()
            except Exception:
                pass
            time.sleep(0.35)

    def connect_online(sym):
        if not user["token"]:
            net_txt.value = "سجل الدخول بحسابك للعب أونلاين"
            net_txt.update()
            return
        rm = room_in.value.strip()
        if not rm:
            return
        state.update({"me": sym, "room": rm, "polling": True, "seen_msgs": set()})
        chat_list.controls.clear()
        reset_board(send_net=False)
        if sym == "X":
            threading.Thread(target=lambda: fb_game.req(f"rooms/{rm}", "PATCH", {
                "fields": {
                    "board": {"arrayValue": {"values": [{"stringValue": ""} for _ in range(9)]}},
                    "turn": {"stringValue": "X"},
                    "player_x": {"stringValue": user["name"]},
                    "player_o": {"stringValue": "..."}
                }
            }, token=user["token"]), daemon=True).start()
        else:
            threading.Thread(target=lambda: fb_game.req(
                f"rooms/{rm}?updateMask.fieldPaths=player_o",
                "PATCH",
                {"fields": {"player_o": {"stringValue": user["name"]}}},
                token=user["token"]
            ), daemon=True).start()
        threading.Thread(target=poll_room, daemon=True).start()

    def listen_lan():
        while state["lan"]:
            try:
                msg = json.loads(state["lan"].recv(1024).decode())
                if msg["type"] == "MOVE":
                    state["board"][msg["idx"]] = msg["symbol"]
                    style_cell(msg["idx"], msg["symbol"])
                    w, p = check_winner(state["board"])
                    if w:
                        on_win(w, p)
                    else:
                        state["turn"] = state["me"]
                        set_status(f"دورك ({state['me']})", "#38bdf8")
                    grid.update()
                    status_badge.update()
                elif msg["type"] == "CHAT":
                    add_bubble("الخصم", msg["sender"], msg["text"])
                    chat_list.update()
                elif msg["type"] == "RESET":
                    reset_board(send_net=False)
            except Exception:
                break

    def host_lan(e):
        state["me"] = "X"
        ip = "127.0.0.1"
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
        except Exception:
            pass
        net_txt.value = f"IP الغرفة: {ip}"
        net_txt.update()

        def srv():
            try:
                st = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                st.bind(("0.0.0.0", 5555))
                st.listen(1)
                state["lan"], addr = st.accept()
                net_txt.value = f"متصل بـ {addr[0]}"
                net_txt.update()
                reset_board(send_net=False)
                listen_lan()
            except Exception:
                pass

        threading.Thread(target=srv, daemon=True).start()

    def join_lan(e):
        ip = ip_in.value.strip()
        if not ip:
            return
        state["me"] = "O"
        try:
            cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            cli.connect((ip, 5555))
            state["lan"] = cli
            net_txt.value = "متصل بالمضيف"
            net_txt.update()
            reset_board(send_net=False)
            threading.Thread(target=listen_lan, daemon=True).start()
        except Exception:
            net_txt.value = "فشل الاتصال"
            net_txt.update()
    def push_online_board(nxt_turn):
        state["sending"] = True
        try:
            fb_game.req(
                f"rooms/{state['room']}?updateMask.fieldPaths=board&updateMask.fieldPaths=turn",
                "PATCH",
                {
                    "fields": {
                        "board": {"arrayValue": {"values": [{"stringValue": c} for c in state["board"]]}},
                        "turn": {"stringValue": nxt_turn}
                    }
                },
                token=user["token"]
            )
        finally:
            state["sending"] = False

    def cell_click(e):
        idx = e.control.data
        if state["board"][idx] != "" or state["over"]:
            return
        if state["mode"] in ("LAN", "ONLINE") and state["turn"] != state["me"]:
            return

        state["board"][idx] = state["turn"]
        style_cell(idx, state["turn"])
        w, p = check_winner(state["board"])

        if w:
            on_win(w, p)
            if state["mode"] == "LAN" and state["lan"]:
                state["lan"].send(json.dumps({"type": "MOVE", "idx": idx, "symbol": state["me"]}).encode())
            elif state["mode"] == "ONLINE":
                nxt = "O" if state["me"] == "X" else "X"
                threading.Thread(target=push_online_board, args=(nxt,), daemon=True).start()
            grid.update()
            status_badge.update()
            return

        if state["mode"] == "AI":
            c_idx = get_computer_move(state["board"], state["diff"])
            if c_idx is not None:
                state["board"][c_idx] = "O"
                style_cell(c_idx, "O")
                w, p = check_winner(state["board"])
                if w:
                    on_win(w, p)
        elif state["mode"] == "LOCAL":
            state["turn"] = "O" if state["turn"] == "X" else "X"
            set_status(f"دور: {state['turn']}", "#38bdf8" if state["turn"] == "X" else "#f43f5e")
        elif state["mode"] == "LAN" and state["lan"]:
            state["lan"].send(json.dumps({"type": "MOVE", "idx": idx, "symbol": state["me"]}).encode())
            state["turn"] = "O" if state["me"] == "X" else "X"
            set_status("انتظر الخصم...", "#94a3b8")
        elif state["mode"] == "ONLINE":
            state["turn"] = "O" if state["me"] == "X" else "X"
            set_status(f"انتظر ({state['turn']})...", "#94a3b8")
            threading.Thread(target=push_online_board, args=(state["turn"],), daemon=True).start()

        grid.update()
        status_badge.update()

    for i in range(9):
        buttons.append(ft.Container(
            content=ft.Text(
                "", size=36, weight="bold", scale=0.0,
                animate_scale=ft.Animation(110, ft.AnimationCurve.EASE_OUT_BACK)
            ),
            width=86,
            height=86,
            bgcolor="#131b2e",
            border=ft.Border.all(1, "#1e293b"),
            border_radius=16,
            alignment=ft.Alignment(0, 0),
            scale=1.0,
            animate_scale=ft.Animation(100, ft.AnimationCurve.EASE_OUT),
            data=i,
            on_click=cell_click
        ))

    grid = ft.Container(
        padding=10,
        bgcolor="#0d1322",
        border_radius=20,
        border=ft.Border.all(1, "#1e293b"),
        content=ft.Column([
            ft.Row(buttons[0:3], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
            ft.Row(buttons[3:6], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
            ft.Row(buttons[6:9], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
        ], spacing=8)
    )

    def reset_board(e=None, send_net=True):
        state.update({"turn": "X", "board": [""] * 9, "over": False})
        for i in range(9):
            style_cell(i, "")
        if state["mode"] in ("LAN", "ONLINE"):
            set_status(
                f"دورك ({state['me']})" if state["me"] == "X" else "انتظر (X)...",
                "#38bdf8" if state["me"] == "X" else "#94a3b8"
            )
            if send_net and state["mode"] == "LAN" and state["lan"]:
                state["lan"].send(json.dumps({"type": "RESET"}).encode())
            elif send_net and state["mode"] == "ONLINE" and state["room"]:
                threading.Thread(target=push_online_board, args=("X",), daemon=True).start()
        else:
            set_status("دورك (X)" if state["mode"] == "AI" else "دور: X", "#38bdf8")
        grid.update()
        status_badge.update()

    def reset_scores(e=None):
        state.update({"sx": 0, "so": 0, "sd": 0})
        sx_txt.value = so_txt.value = sd_txt.value = "0"
        chat_list.controls.clear()
        scoreboard.update()
        chat_list.update()
        threading.Thread(target=save_scores, daemon=True).start()
        reset_board(send_net=False)

    def logout(e):
        state["polling"] = False
        user["uid"] = user["token"] = None
        reset_scores()
        game_view.visible = False
        game_view.opacity = 0.0
        game_view.offset = ft.Offset(0, 0.05)
        login_view.visible = True
        page.update()

    ai_bar = ft.Row([
        ft.Text("المستوى:", size=13, color="#94a3b8"),
        ft.Dropdown(
            value="HARD",
            width=140,
            height=40,
            text_size=13,
            bgcolor="#131b2e",
            border_radius=10,
            options=[
                ft.DropdownOption("EASY", "سهل"),
                ft.DropdownOption("MEDIUM", "متوسط"),
                ft.DropdownOption("HARD", "صعب"),
                ft.DropdownOption("IMPOSSIBLE", "مستحيل")
            ],
            on_select=lambda e: (state.update({"diff": e.control.value}), reset_board(send_net=False))
        )
    ], alignment=ft.MainAxisAlignment.CENTER)

    ip_in = ft.TextField(label="IP المضيف", width=120, height=40, text_size=12, bgcolor="#131b2e", border_radius=10)
    lan_bar = ft.Row([
        ft.Button("إنشاء", on_click=host_lan, bgcolor="#10b981", color="white"),
        ip_in,
        ft.Button("دخول", on_click=join_lan, bgcolor="#3b82f6", color="white")
    ], visible=False, alignment=ft.MainAxisAlignment.CENTER)

    room_in = ft.TextField(label="رقم الغرفة", width=110, height=40, text_size=12, bgcolor="#131b2e", border_radius=10)
    on_bar = ft.Row([
        room_in,
        ft.Button("إنشاء X", on_click=lambda e: connect_online("X"), bgcolor="#8b5cf6", color="white"),
        ft.Button("دخول O", on_click=lambda e: connect_online("O"), bgcolor="#3b82f6", color="white")
    ], visible=False, alignment=ft.MainAxisAlignment.CENTER)

    def change_mode(e):
        m = e.control.value
        state.update({"mode": m, "polling": False})
        net_txt.value = ""
        ai_bar.visible, lan_bar.visible, on_bar.visible = (m == "AI"), (m == "LAN"), (m == "ONLINE")
        chat_box.visible = m in ("LAN", "ONLINE")
        o_label.value = "الكمبيوتر (O)" if m == "AI" else "الخصم (O)"
        game_view.update()
        reset_board(send_net=False)

    mode_dd = ft.Dropdown(
        value="AI",
        width=280,
        height=44,
        text_size=14,
        bgcolor="#131b2e",
        border_color="#38bdf8",
        border_radius=12,
        options=[
            ft.DropdownOption("AI", "ضد الكمبيوتر 🤖"),
            ft.DropdownOption("LOCAL", "لاعبين 👥"),
            ft.DropdownOption("LAN", "شبكة محلية 📡"),
            ft.DropdownOption("ONLINE", "أونلاين 🌐")
        ],
        on_select=change_mode
    )

    scoreboard = ft.Container(
        bgcolor="#131b2e",
        border=ft.Border.all(1, "#334155"),
        padding=10,
        border_radius=16,
        width=320,
        content=ft.Row([
            ft.Column([p_label, sx_txt], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
            ft.Column([ft.Text("تعادل", size=12, color="#94a3b8"), sd_txt], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
            ft.Column([o_label, so_txt], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
        ], alignment=ft.MainAxisAlignment.SPACE_AROUND)
    )

    game_view = ft.Column(
        visible=False,
        opacity=0.0,
        offset=ft.Offset(0, 0.05),
        animate_opacity=150,
        animate_offset=ft.Animation(150, ft.AnimationCurve.EASE_OUT),
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=10,
        controls=[
            ft.Row([
                ft.Text("X O PRO", size=22, weight="bold", color="#38bdf8"),
                ft.IconButton(ft.Icons.LOGOUT, icon_color="#f43f5e", on_click=logout)
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, width=320),
            mode_dd,
            ai_bar,
            lan_bar,
            on_bar,
            net_txt,
            scoreboard,
            status_badge,
            grid,
            ft.Row([
                ft.Button("جولة جديدة", on_click=reset_board, bgcolor="#3b82f6", color="white"),
                ft.OutlinedButton("تصفير النقاط", on_click=reset_scores)
            ], alignment=ft.MainAxisAlignment.CENTER),
            chat_box
        ]
    )

    page.add(login_view, game_view)


if __name__ == "__main__":
    ft.run(main, host="0.0.0.0", port=8550)
