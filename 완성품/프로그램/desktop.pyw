from tkinter import Tk, messagebox
import traceback

from desktop_app import Desktop

if __name__=="__main__":
    root=Tk()
    try:
        app=Desktop(root)
        root.mainloop()
    except Exception:
        messagebox.showerror("로컬 전사를 열 수 없습니다",traceback.format_exc(),parent=root)
        raise
