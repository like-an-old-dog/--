import tkinter as tk
from tkinter import messagebox
import asyncio
import threading
import json
import websockets
from bleak import BleakScanner, BleakClient

# 蓝牙心率带的标准 UUID
HR_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HR_CHAR_UUID = "00002a37-0000-1000-8000-00805f9b34fb"

# WebSocket 客户端集合
connected_clients = set()

async def ws_handler(websocket):
    """处理 OBS 网页组件的 WebSocket 连接"""
    connected_clients.add(websocket)
    try:
        await websocket.wait_closed()
    finally:
        connected_clients.remove(websocket)

async def broadcast_bpm(bpm):
    """将心率数据广播给所有已连接的 OBS 组件"""
    if connected_clients:
        message = json.dumps({"bpm": bpm})
        # 兼容不同版本的 websockets 库
        for client in list(connected_clients):
            try:
                await client.send(message)
            except Exception:
                pass

class HeartRateApp:
    def __init__(self, root, loop):
        self.root = root
        self.loop = loop
        self.client = None
        self.devices = []

        self.root.title("本地心率广播软件 (Python版)")
        self.root.geometry("400x350")
        self.root.configure(bg="#121212")

        # UI 元素
        self.title_label = tk.Label(root, text="BLE 心率监视器", font=("Arial", 16, "bold"), bg="#121212", fg="white")
        self.title_label.pack(pady=10)

        self.scan_btn = tk.Button(root, text="🔍 扫描蓝牙设备", command=self.start_scan, bg="#2563eb", fg="white", font=("Arial", 12))
        self.scan_btn.pack(pady=5)

        self.device_listbox = tk.Listbox(root, width=40, height=6, bg="#1e1e1e", fg="white", selectbackground="#3b82f6")
        self.device_listbox.pack(pady=5)

        self.connect_btn = tk.Button(root, text="🔗 连接选中的设备", command=self.start_connect, bg="#059669", fg="white", font=("Arial", 12))
        self.connect_btn.pack(pady=5)

        self.bpm_label = tk.Label(root, text="-- BPM", font=("Arial", 40, "bold"), bg="#121212", fg="#ff3366")
        self.bpm_label.pack(pady=15)

    def start_scan(self):
        self.scan_btn.config(text="扫描中...", state=tk.DISABLED)
        self.device_listbox.delete(0, tk.END)
        asyncio.run_coroutine_threadsafe(self.scan_ble(), self.loop)

    async def scan_ble(self):
        try:
            self.devices = await BleakScanner.discover(timeout=5.0)
            # 过滤出名字不为空的设备（或者你可以移除 if 条件以显示所有设备）
            self.devices = [d for d in self.devices if d.name]
            
            def update_list():
                for d in self.devices:
                    self.device_listbox.insert(tk.END, f"{d.name} ({d.address})")
                self.scan_btn.config(text="🔍 重新扫描蓝牙", state=tk.NORMAL)
            
            self.root.after(0, update_list)
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror("扫描错误", str(e)))
            self.root.after(0, lambda: self.scan_btn.config(text="🔍 扫描蓝牙设备", state=tk.NORMAL))

    def start_connect(self):
        selection = self.device_listbox.curselection()
        if not selection:
            messagebox.showwarning("提示", "请先选择一个设备！")
            return
        
        device = self.devices[selection[0]]
        self.connect_btn.config(text="连接中...", state=tk.DISABLED)
        asyncio.run_coroutine_threadsafe(self.connect_ble(device), self.loop)

    async def connect_ble(self, device):
        try:
            self.client = BleakClient(device.address)
            await self.client.connect()
            await self.client.start_notify(HR_CHAR_UUID, self.hr_data_handler)
            
            self.root.after(0, lambda: self.connect_btn.config(text=f"已连接: {device.name}"))
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror("连接失败", str(e)))
            self.root.after(0, lambda: self.connect_btn.config(text="🔗 连接选中的设备", state=tk.NORMAL))

    def hr_data_handler(self, sender, data):
        """解析心率蓝牙数据包"""
        flags = data[0]
        # 判断是 8-bit 还是 16-bit 心率数据
        if flags & 0x01:
            bpm = int.from_bytes(data[1:3], byteorder='little')
        else:
            bpm = data[1]
        
        # 1. 更新桌面 UI (需要回到主线程)
        self.root.after(0, lambda: self.bpm_label.config(text=f"{bpm} BPM"))
        # 2. 通过 WebSocket 发送给 OBS组件
        asyncio.run_coroutine_threadsafe(broadcast_bpm(bpm), self.loop)

async def start_websocket_server():
    """启动本地 WebSocket 服务器"""
    async with websockets.serve(ws_handler, "localhost", 8765):
        await asyncio.Future()  # 永远运行

def run_asyncio_loop(loop):
    """在独立线程中运行 asyncio 事件循环"""
    asyncio.set_event_loop(loop)
    # 同时启动 WebSocket 服务器
    loop.create_task(start_websocket_server())
    loop.run_forever()

if __name__ == "__main__":
    # 创建后台事件循环
    bg_loop = asyncio.new_event_loop()
    t = threading.Thread(target=run_asyncio_loop, args=(bg_loop,), daemon=True)
    t.start()

    # 启动 Tkinter 主界面
    root = tk.Tk()
    app = HeartRateApp(root, bg_loop)
    root.mainloop()