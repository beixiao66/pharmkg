import sys
from getpass import getpass
from pathlib import Path

from sqlalchemy.exc import IntegrityError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import SessionLocal
from app.models import AdminAudit, AppUser
from app.security import hash_password


def main():
    name = input('新管理员用户名（3–64 字符）：').strip()
    password = getpass('新密码（12–128 字符）：')
    if not 3 <= len(name) <= 64 or not 12 <= len(password) <= 128 or not password.strip():
        raise SystemExit('用户名或密码不符合要求')
    if getpass('确认密码：') != password:
        raise SystemExit('两次输入不一致')
    try:
        with SessionLocal.begin() as db:
            account = AppUser(username=name, password_hash=hash_password(password), role='admin')
            db.add(account)
            db.flush()
            db.add(AdminAudit(actor_id=account.id, action='初始化管理员',
                              target=f'账号 #{account.id}', reason='本地命令行初始化'))
    except IntegrityError:
        raise SystemExit('创建失败，请使用未注册的用户名。不会提升已有账号权限。') from None
    print('管理员已创建，请从登录页登录。')


if __name__ == '__main__':
    main()
