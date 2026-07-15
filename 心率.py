import customtkinter as ctk
import tkinter.messagebox as messagebox
import asyncio
import threading
import json
import websockets
import os
import urllib.request
import sys
import tempfile
from collections import deque
from bleak import BleakScanner, BleakClient
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# 蓝牙心率带标准 UUID
HR_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HR_CHAR_UUID = "00002a37-0000-1000-8000-00805f9b34fb"

connected_clients = set()
ws_stop_event = None  


WIDGET_HTML_CONTENT = """<!DOCTYPE html>
<html lang="zh">
<head>
  <meta charset="utf-8">
  <style>
    body { margin: 0; padding: 0; height: 100vh; display: flex; justify-content: center; align-items: center; background: transparent; overflow: hidden; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
    #statusDot { position: fixed; top: 15px; right: 15px; width: 12px; height: 12px; border-radius: 50%; background-color: #ef4444; box-shadow: 0 0 8px rgba(0,0,0,0.2); transition: background-color 0.3s; }
    .widget-container { display: flex; align-items: center; justify-content: center; }
    .heart-icon { color: #ff3b30; font-size: 80px; margin-right: 25px; animation: pulse 1s infinite; }
    .bpm-value { color: #ffffff; font-size: 130px; font-weight: 800; font-variant-numeric: tabular-nums; text-shadow: 0px 4px 15px rgba(0,0,0,0.1); }
    @keyframes pulse { 0% { transform: scale(1); } 15% { transform: scale(1.15); } 30% { transform: scale(1); } 100% { transform: scale(1); } }
  </style>
</head>
<body>
  <div class="widget-container">
    <div class="heart-icon">❤️</div>
    <div class="bpm-value" id="bpmDisplay">--</div>
  </div>
  <script>
    function connectWS() {
      const ws = new WebSocket('ws://127.0.0.1:8765');
      const dot = document.getElementById('statusDot');
      const display = document.getElementById('bpmDisplay');
      ws.onopen = () => { dot.style.backgroundColor = '#10b981'; };
      ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (data.type === "bpm") display.innerText = data.value;
        else if (data.bpm) display.innerText = data.bpm;
      };
      ws.onclose = () => {
        dot.style.backgroundColor = '#ef4444';
        display.innerText = '--';
        setTimeout(connectWS, 2000);
      };
    }
    connectWS();
  </script>
</body>
</html>"""
# =================================================

async def ws_handler(websocket):
    print("\n🟢 [系统提示] OBS网页挂件已成功连接！")
    connected_clients.add(websocket)
    try:
        await websocket.send(json.dumps({"type": "theme", "value": "glass"}))
        async for msg in websocket:
            pass
    except Exception:
        pass
    finally:
        connected_clients.remove(websocket)
        print("\n🔴 [系统提示] OBS网页挂件已断开连接！")

async def broadcast_data(data_dict):
    if connected_clients:
        message = json.dumps(data_dict)
        for client in list(connected_clients):
            try:
                await client.send(message)
            except Exception:
                pass

class GlassmorphismHRApp(ctk.CTk):
    def __init__(self, loop):
        super().__init__()
        self.loop = loop
        self.client = None
        self.devices = [] 
        self.device_map = {} 
        self.is_connected = False
        
        self.hr_history = deque([0]*60, maxlen=60)

        ctk.set_appearance_mode("dark")  
        ctk.set_default_color_theme("dark-blue")
        self.title("HR Client - 终极稳定版")
        self.geometry("850x550")
        self.configure(fg_color="#18181b") 

        # 在软件启动时，自动在系统的临时文件夹(Temp)里生成 html 文件，完美隐藏
        self.temp_html_path = os.path.join(tempfile.gettempdir(), "obs_hr_widget_pro.html")
        with open(self.temp_html_path, "w", encoding="utf-8") as f:
            f.write(WIDGET_HTML_CONTENT)

        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        self.top_bar = ctk.CTkFrame(self, height=40, fg_color="#27272a", corner_radius=0)
        self.top_bar.pack(fill="x", side="top")
        
        self.status_label = ctk.CTkLabel(self.top_bar, text="⚫ 尚未连接设备", text_color="#a1a1aa", font=("Arial", 12, "bold"))
        self.status_label.pack(side="right", padx=20, pady=10)
        
        self.title_label = ctk.CTkLabel(self.top_bar, text="HR Client 1.0 - [ 终极防崩溃版 ]", text_color="#e4e4e7", font=("Arial", 14, "bold"))
        self.title_label.pack(side="left", padx=20, pady=10)

        self.main_container = ctk.CTkFrame(self, fg_color="transparent")
        self.main_container.pack(fill="both", expand=True, padx=20, pady=20)

        self.left_panel = ctk.CTkFrame(self.main_container, fg_color="#27272a", corner_radius=15)
        self.left_panel.pack(side="left", fill="both", expand=True, padx=(0, 10))
        
        self.bpm_title = ctk.CTkLabel(self.left_panel, text="CURRENT BPM", text_color="#a1a1aa", font=("Arial", 12))
        self.bpm_title.pack(pady=(20, 0))

        self.bpm_display = ctk.CTkFrame(self.left_panel, fg_color="transparent")
        self.bpm_display.pack(pady=10)
        
        self.heart_icon = ctk.CTkLabel(self.bpm_display, text="❤️", font=("Arial", 40))
        self.heart_icon.pack(side="left", padx=10)
        
        self.bpm_label = ctk.CTkLabel(self.bpm_display, text="--", font=("Arial", 65, "bold"), text_color="#ffffff")
        self.bpm_label.pack(side="left")

        self.list_title = ctk.CTkLabel(self.left_panel, text="可用蓝牙设备:", text_color="#a1a1aa", font=("Arial", 11))
        self.list_title.pack(anchor="w", padx=25, pady=(5, 0))

        self.scrollable_list = ctk.CTkScrollableFrame(self.left_panel, height=130, fg_color="#18181b", corner_radius=10)
        self.scrollable_list.pack(fill="x", padx=20, pady=5)
        
        self.radio_var = ctk.StringVar(value="")

        self.control_frame = ctk.CTkFrame(self.left_panel, fg_color="transparent")
        self.control_frame.pack(fill="x", pady=10, padx=20)

        self.scan_btn = ctk.CTkButton(self.control_frame, text="🔍 重新扫描", width=120, fg_color="#3b82f6", hover_color="#2563eb", command=self.start_scan)
        self.scan_btn.pack(side="left", expand=True, padx=5)
        
        self.connect_btn = ctk.CTkButton(self.control_frame, text="🔗 连接选中设备", width=120, fg_color="#10b981", hover_color="#059669", command=self.toggle_connection)
        self.connect_btn.pack(side="right", expand=True, padx=5)

        self.right_panel = ctk.CTkFrame(self.main_container, fg_color="#27272a", corner_radius=15)
        self.right_panel.pack(side="right", fill="both", expand=True, padx=(10, 0))
        
        self.chart_title = ctk.CTkLabel(self.right_panel, text="实时心率监控图层 (BPM / Time)", text_color="#a1a1aa", font=("Arial", 12))
        self.chart_title.pack(pady=(15, 0))

        plt.style.use('dark_background')
        self.fig, self.ax = plt.subplots(figsize=(4.5, 3), dpi=100)
        bg_color = '#27272a' 
        self.fig.patch.set_facecolor(bg_color)
        self.ax.set_facecolor(bg_color)
        
        self.ax.set_ylim(40, 180) 
        self.ax.set_xlim(0, 60)
        self.ax.tick_params(colors='#a1a1aa', labelsize=9) 
        self.ax.spines['top'].set_visible(False)
        self.ax.spines['right'].set_visible(False)
        self.ax.spines['bottom'].set_color('#52525b')
        self.ax.spines['left'].set_color('#52525b')
        self.ax.grid(True, color='#3f3f46', linestyle='--', linewidth=0.5)
        
        self.line, = self.ax.plot(range(60), self.hr_history, color='#ef4444', linewidth=2.5) 

        self.canvas = FigureCanvasTkAgg(self.fig, master=self.right_panel)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=10)

        self.copy_btn = ctk.CTkButton(self, text="📋 复制浏览器 URL", fg_color="#3f3f46", hover_color="#52525b", command=self.copy_url)
        self.copy_btn.pack(side="bottom", pady=15, padx=20, anchor="e")

        self.update_chart()

    def on_closing(self):
        self.withdraw()
        if ws_stop_event:
            self.loop.call_soon_threadsafe(ws_stop_event.set)
        sys.stderr = open(os.devnull, 'w')
        os._exit(0)

    def update_chart(self):
        try:
            self.line.set_ydata(self.hr_history)
            self.canvas.draw_idle()
        except Exception:
            pass
        finally:
            self.after(1000, self.update_chart)

    def copy_url(self):
        # 复制的 URL 直接指向系统生成的隐藏临时文件
        file_url = "file:///" + urllib.request.pathname2url(self.temp_html_path)
        self.clipboard_clear()
        self.clipboard_append(file_url)
        self.update()
        self.copy_btn.configure(text="✅ URL 已复制", fg_color="#10b981")
        self.after(2000, lambda: self.copy_btn.configure(text="📋 复制 OBS 浏览器 URL", fg_color="#3f3f46"))

    def start_scan(self):
        self.scan_btn.configure(state="disabled", text="扫描中...")
        for widget in self.scrollable_list.winfo_children():
            widget.destroy()
        self.radio_var.set("")
        
        loading_lbl = ctk.CTkLabel(self.scrollable_list, text="正在搜索周围设备...", text_color="#a1a1aa")
        loading_lbl.pack(pady=10)
        asyncio.run_coroutine_threadsafe(self.scan_ble(), self.loop)

    async def scan_ble(self):
        try:
            self.devices = await BleakScanner.discover(timeout=6.0)
            self.devices = [d for d in self.devices if d.name]
            
            def update_ui():
                self.device_map.clear()
                for widget in self.scrollable_list.winfo_children():
                    widget.destroy()

                if self.devices:
                    for d in self.devices:
                        display_str = f"{d.name} ({d.address})"
                        self.device_map[display_str] = d 
                        rb = ctk.CTkRadioButton(self.scrollable_list, text=display_str, variable=self.radio_var, value=display_str, font=("Arial", 12))
                        rb.pack(anchor="w", pady=6, padx=10)
                        
                    first_str = f"{self.devices[0].name} ({self.devices[0].address})"
                    self.radio_var.set(first_str)
                else:
                    no_dev_lbl = ctk.CTkLabel(self.scrollable_list, text="未找到任何设备", text_color="#ef4444")
                    no_dev_lbl.pack(pady=10)
                    
                self.scan_btn.configure(state="normal", text="🔍 重新扫描")
            self.after(0, update_ui)
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("扫描错误", str(e)))
            self.after(0, lambda: self.scan_btn.configure(state="normal", text="🔍 重新扫描"))

    def toggle_connection(self):
        if self.is_connected:
            self.connect_btn.configure(state="disabled", text="断开中...")
            asyncio.run_coroutine_threadsafe(self.disconnect_ble(), self.loop)
        else:
            selected_str = self.radio_var.get()
            if not selected_str:
                messagebox.showwarning("提示", "请在上面的列表中点选一个设备！")
                return
            target_device = self.device_map.get(selected_str)
            if target_device:
                self.connect_btn.configure(state="disabled", text="连接中...")
                self.status_label.configure(text="🟡 连接中...", text_color="#eab308")
                self.scan_btn.configure(state="disabled") 
                asyncio.run_coroutine_threadsafe(self.connect_ble(target_device), self.loop)

    async def connect_ble(self, device):
        try:
            self.client = BleakClient(device.address)
            await self.client.connect()
            await self.client.start_notify(HR_CHAR_UUID, self.hr_data_handler)
            self.is_connected = True
            
            self.after(0, lambda: self.status_label.configure(text=f"🟢 已连接: {device.name[:15]}", text_color="#10b981"))
            self.after(0, lambda: self.connect_btn.configure(text="❌ 断开连接", state="normal", fg_color="#ef4444", hover_color="#dc2626"))
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("连接失败", f"报错: {str(e)}"))
            self.after(0, lambda: self.status_label.configure(text="🔴 连接失败", text_color="#ef4444"))
            self.after(0, lambda: self.connect_btn.configure(state="normal", text="🔗 连接选中设备", fg_color="#10b981", hover_color="#059669"))
            self.after(0, lambda: self.scan_btn.configure(state="normal"))

    async def disconnect_ble(self):
        try:
            if self.client and self.client.is_connected:
                await self.client.disconnect()
            
            self.is_connected = False
            self.hr_history.clear()
            self.hr_history.extend([0]*60)
            
            self.after(0, lambda: self.bpm_label.configure(text="--"))
            self.after(0, lambda: self.status_label.configure(text="⚫ 已断开连接", text_color="#a1a1aa"))
            self.after(0, lambda: self.connect_btn.configure(text="🔗 连接选中设备", state="normal", fg_color="#10b981", hover_color="#059669"))
            self.after(0, lambda: self.scan_btn.configure(state="normal"))
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("断开错误", str(e)))
            self.after(0, lambda: self.connect_btn.configure(state="normal", text="❌ 断开连接"))

    def hr_data_handler(self, sender, data):
        flags = data[0]
        bpm = int.from_bytes(data[1:3], byteorder='little') if (flags & 0x01) else data[1]
        
        self.hr_history.append(bpm)
        self.after(0, lambda: self.bpm_label.configure(text=str(bpm)))
        asyncio.run_coroutine_threadsafe(broadcast_data({"type": "bpm", "value": bpm}), self.loop)

async def start_websocket_server():
    global ws_stop_event
    ws_stop_event = asyncio.Event()
    try:
        async with websockets.serve(ws_handler, "127.0.0.1", 8765):
            print("✅ WebSocket 服务器启动成功: ws://127.0.0.1:8765")
            await ws_stop_event.wait()
    except OSError:
        print("\n❌ 严重错误: 8765 端口被占用！请在任务管理器清理 python 进程。\n")

# ================= 救命的两行代码在这里 =================
_persistent_tasks = set()

def run_asyncio_loop(loop):
    asyncio.set_event_loop(loop)
    task = loop.create_task(start_websocket_server())
    # 将任务存入全局集合，赐予"强引用免死金牌"，绝对不会再被 GC 杀掉了！
    _persistent_tasks.add(task)
    loop.run_forever()
# =========================================================

if __name__ == "__main__":
    import os
    import sys
    
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    bg_loop = asyncio.new_event_loop()
    threading.Thread(target=run_asyncio_loop, args=(bg_loop,), daemon=True).start()

    app = GlassmorphismHRApp(bg_loop)
    app.mainloop()