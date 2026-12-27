import { useState } from "react";
import type { FormEvent } from "react";
import { Card, CardHeading, Field, PageHeading } from "../components";
import { accountApi } from "../api";
import { roleLabel } from "../access";
import { useDemo } from "../state";

const message = (error: unknown) => (error instanceof Error ? error.message : "Không lưu được thay đổi");

function useSave(done: string) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  async function save(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await action();
      setNote(done);
      window.dispatchEvent(new Event("auth:refresh"));
      return true;
    } catch (reason) {
      setError(message(reason));
      return false;
    } finally {
      setBusy(false);
    }
  }
  const result = <>{error && <p role="alert">{error}</p>}{note && <p role="status">{note}</p>}</>;
  return { busy, save, setError, result };
}

function NameForm({ current }: { current: string }) {
  const [name, setName] = useState(current);
  const { busy, save, result } = useSave("Đã lưu họ tên.");
  return (
    <form className="flow-form" onSubmit={(e) => { e.preventDefault(); void save(() => accountApi.rename(name.trim())); }}>
      <Field label="Họ và tên">
        <input required maxLength={200} pattern=".*\S.*" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      {result}
      <button className="button" disabled={busy || !name.trim() || name.trim() === current}>Lưu</button>
    </form>
  );
}

function PasswordForm({ email }: { email: string }) {
  const { busy, save, setError, result } = useSave("Đã đổi mật khẩu. Các thiết bị khác đã được đăng xuất.");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget, data = new FormData(form);
    const next = String(data.get("next"));
    if (next !== data.get("again")) return setError("Hai lần nhập mật khẩu mới chưa giống nhau");
    if (await save(() => accountApi.changePassword(String(data.get("current")), next))) form.reset();
  }
  return (
    <form className="flow-form" onSubmit={submit}>
      {/* Tells password managers which account the new password belongs to. */}
      <input hidden type="email" autoComplete="username" value={email} readOnly />
      <Field label="Mật khẩu hiện tại"><input required type="password" name="current" autoComplete="current-password" /></Field>
      <Field label="Mật khẩu mới" hint="Ít nhất 10 ký tự, có chữ và số.">
        <input required type="password" name="next" minLength={10} maxLength={128} autoComplete="new-password" />
      </Field>
      <Field label="Nhập lại mật khẩu mới"><input required type="password" name="again" autoComplete="new-password" /></Field>
      {result}
      <button className="button" disabled={busy}>Đổi mật khẩu</button>
    </form>
  );
}

export function AccountPage() {
  const { state } = useDemo();
  const account = state.accounts.find((item) => item.id === state.accountId);
  if (!account) return null;
  return (
    <>
      <PageHeading title="Tài khoản" />
      <div className="account-grid">
        <Card>
          <CardHeading title="Thông tin" />
          <dl className="detail-list">
            <dt>Email</dt><dd>{account.email}</dd>
            <dt>Vai trò</dt><dd>{state.serverRoles.map((role) => roleLabel[role]).join(", ")}</dd>
          </dl>
          <NameForm key={account.fullName} current={account.fullName} />
        </Card>
        <Card>
          <CardHeading title="Đổi mật khẩu" />
          <PasswordForm email={account.email} />
        </Card>
      </div>
    </>
  );
}
