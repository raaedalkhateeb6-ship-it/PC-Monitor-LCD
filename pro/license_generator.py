r"""
PC Monitor LCD Pro - License Generator.  KEEP THIS PROGRAM AND private_key.pem ONLY ON YOUR PC.

1. First run: click "Create key pair". This makes private_key.pem next to the program.
   Back it up - without it you cannot make licenses for dashboards built with its public key.
2. Send the PUBLIC key (safe to share) so the dashboard + firmware are built with it.
3. For each customer: paste the Device ID shown in their dashboard, type the name,
   click Generate, and send them the license key.

Run:  python license_generator.py      (needs: pip install ecdsa)
"""
import csv
import datetime
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import license_core as L  # noqa: E402

VERSION = "1.0"
FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
KEY_FILE = os.path.join(APP_DIR, "private_key.pem")
LOG_FILE = os.path.join(APP_DIR, "licenses_issued.csv")


class Generator:
    def __init__(self, root):
        self.root = root
        root.title(f"PC Monitor LCD Pro - License Generator  v{VERSION}")
        root.resizable(False, False)
        try:
            icon = os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "icon.ico")
            if os.path.exists(icon):
                root.iconbitmap(icon)
        except Exception:
            pass
        self.sk = None
        pad = {"padx": 6, "pady": 4}

        # --- key
        f = ttk.LabelFrame(root, text="Signing key")
        f.grid(row=0, column=0, sticky="ew", **pad)
        self.key_status = ttk.Label(f, text="")
        self.key_status.grid(row=0, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(f, text="Public key").grid(row=1, column=0, sticky="w", **pad)
        self.pub_var = tk.StringVar()
        ttk.Entry(f, textvariable=self.pub_var, width=60, state="readonly").grid(row=1, column=1, **pad)
        ttk.Button(f, text="Copy", command=lambda: self.copy(self.pub_var.get())).grid(row=1, column=2, **pad)
        bf = ttk.Frame(f)
        bf.grid(row=2, column=0, columnspan=3, sticky="w", **pad)
        self.create_btn = ttk.Button(bf, text="Create key pair", command=self.create_key)
        self.create_btn.pack(side="left", padx=(0, 6))
        ttk.Button(bf, text="Back up key...", command=self.backup_key).pack(side="left", padx=(0, 6))
        ttk.Button(bf, text="Load key...", command=self.import_key).pack(side="left")

        # --- new license
        f = ttk.LabelFrame(root, text="New license")
        f.grid(row=1, column=0, sticky="ew", **pad)
        ttk.Label(f, text="Device ID").grid(row=0, column=0, sticky="w", **pad)
        self.id_var = tk.StringVar()
        ttk.Entry(f, textvariable=self.id_var, width=28).grid(row=0, column=1, sticky="w", **pad)
        ttk.Label(f, text="Customer name").grid(row=1, column=0, sticky="w", **pad)
        self.name_var = tk.StringVar()
        ttk.Entry(f, textvariable=self.name_var, width=28).grid(row=1, column=1, sticky="w", **pad)
        ttk.Label(f, text=f"(max {L.NAME_MAX} English characters, shown on the LCD)").grid(
            row=1, column=2, sticky="w", **pad)
        ttk.Button(f, text="Generate license", command=self.generate).grid(row=2, column=1, sticky="w", **pad)

        # --- output
        f = ttk.LabelFrame(root, text="License key (send this to the customer)")
        f.grid(row=2, column=0, sticky="ew", **pad)
        self.out = tk.Text(f, width=78, height=4, wrap="char", font=("Consolas", 10))
        self.out.grid(row=0, column=0, columnspan=3, **pad)
        ttk.Button(f, text="Copy", command=lambda: self.copy(self.out.get("1.0", "end").strip())).grid(
            row=1, column=0, sticky="w", **pad)
        ttk.Button(f, text="Save as .lic file...", command=self.save_lic).grid(row=1, column=1, sticky="w", **pad)

        # --- history
        f = ttk.LabelFrame(root, text="Issued licenses (double-click to show the key)")
        f.grid(row=3, column=0, sticky="ew", **pad)
        self.tree = ttk.Treeview(f, columns=("date", "id", "name"), show="headings", height=6)
        for c, w in (("date", 140), ("id", 170), ("name", 200)):
            self.tree.heading(c, text=c.title() if c != "id" else "Device ID")
            self.tree.column(c, width=w)
        self.tree.grid(row=0, column=0, **pad)
        self.tree.bind("<Double-1>", self.show_old)
        self.keys = {}

        self.load_key()
        self.load_log()

    # ---------- key handling
    def load_key(self):
        self.sk = None
        if os.path.exists(KEY_FILE):
            try:
                with open(KEY_FILE, encoding="utf-8") as fh:
                    self.sk = L.load_private_key(fh.read())
            except Exception as e:
                messagebox.showerror("Key error", f"Cannot read {KEY_FILE}:\n{e}")
        if self.sk:
            self.pub_var.set(L.public_key_hex(self.sk))
            self.key_status.config(text=f"Key loaded: {KEY_FILE}", foreground="green")
            self.create_btn.config(state="disabled")
        else:
            self.pub_var.set("")
            self.key_status.config(text="No key yet - click 'Create key pair' (only once!)", foreground="red")
            self.create_btn.config(state="normal")

    def create_key(self):
        if os.path.exists(KEY_FILE):
            return
        if not messagebox.askokcancel(
                "Create key pair",
                "This creates your private signing key.\n\n"
                "Do this ONCE. Licenses only work with dashboards built with the matching public key.\n"
                "Back the key up afterwards (USB stick / safe place). Continue?"):
            return
        sk = L.new_private_key()
        with open(KEY_FILE, "w", encoding="utf-8") as fh:
            fh.write(sk.to_pem().decode())
        self.load_key()
        messagebox.showinfo("Key created",
                            "Key pair created.\n\nNow copy the PUBLIC key and send it so the dashboard "
                            "and firmware can be built with it. Never share private_key.pem.")

    def backup_key(self):
        if not self.sk:
            return
        p = filedialog.asksaveasfilename(defaultextension=".pem", initialfile="private_key_backup.pem",
                                         filetypes=[("PEM key", "*.pem")])
        if p:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(self.sk.to_pem().decode())
            messagebox.showinfo("Backup", f"Saved to {p}\nKeep it somewhere safe and private.")

    def import_key(self):
        p = filedialog.askopenfilename(filetypes=[("PEM key", "*.pem")])
        if not p:
            return
        try:
            with open(p, encoding="utf-8") as fh:
                text = fh.read()
            L.load_private_key(text)
        except Exception as e:
            messagebox.showerror("Key error", f"Not a valid key:\n{e}")
            return
        if os.path.exists(KEY_FILE) and not messagebox.askyesno(
                "Replace key", "Replace the current key with this one?"):
            return
        with open(KEY_FILE, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.load_key()

    # ---------- licenses
    def generate(self):
        if not self.sk:
            messagebox.showerror("No key", "Create or load a key first.")
            return
        try:
            dev = L.parse_device_id(self.id_var.get())
            key = L.make_license(self.sk, dev, self.name_var.get())
        except L.LicenseError as e:
            messagebox.showerror("Cannot make license", str(e))
            return
        self.out.delete("1.0", "end")
        self.out.insert("1.0", key)
        self.copy(key)
        self.log(dev, self.name_var.get().strip(), key)

    def log(self, dev, name, key):
        new = not os.path.exists(LOG_FILE)
        with open(LOG_FILE, "a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["date", "device_id", "name", "license_key"])
            w.writerow([datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), L.format_device_id(dev), name, key])
        self.load_log()

    def load_log(self):
        self.tree.delete(*self.tree.get_children())
        self.keys.clear()
        if not os.path.exists(LOG_FILE):
            return
        with open(LOG_FILE, newline="", encoding="utf-8") as fh:
            for row in list(csv.DictReader(fh))[::-1]:
                iid = self.tree.insert("", "end", values=(row["date"], row["device_id"], row["name"]))
                self.keys[iid] = row["license_key"]

    def show_old(self, _e):
        sel = self.tree.selection()
        if sel:
            self.out.delete("1.0", "end")
            self.out.insert("1.0", self.keys[sel[0]])

    def save_lic(self):
        key = self.out.get("1.0", "end").strip()
        if not key:
            return
        p = filedialog.asksaveasfilename(defaultextension=".lic", filetypes=[("License", "*.lic")],
                                         initialfile=(self.name_var.get().strip() or "license") + ".lic")
        if p:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(key + "\n")

    def copy(self, text):
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except Exception:
        pass
    Generator(root)
    root.mainloop()
