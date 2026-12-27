import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { accountApi, api } from "../api";
import type { AdminAccount, StaffMember } from "../api";
import { History, Users } from "lucide-react";
import { roleLabel } from "../access";
import type { RoleCode } from "../access";
import {
  Card,
  CardHeading,
  Field,
  Modal,
  Notice,
  PageHeading,
} from "../components";
import { useDemo } from "../state";

const reviewStatus = {
  pending: "Chờ rà soát",
  "in-review": "Đang sửa",
  released: "Đã ghi nhận mẫu",
} as const;

export function DataReview() {
  const { state, updateDataReview } = useDemo();
  const allowed = state.serverPermissions.includes("catalog.edit");
  return (
    <>
      <PageHeading
        title="Rà soát và sửa dữ liệu"
      />
      {allowed ? (
        <Notice>
          Thay đổi chỉ lưu trong phiên trình duyệt. Đây không phải phát hành
          danh mục thật và không kết nối DAV hay DDInter.
        </Notice>
      ) : (
        <Notice tone="warning">
          Ngữ cảnh HCP hiện tại chỉ có quyền xem ca bệnh nhân. Quyền sửa dữ liệu
          danh mục thuộc role medical reviewer.
        </Notice>
      )}
      <Card className="table-card">
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Mã</th>
                <th>Hạng mục</th>
                <th>Giá trị mẫu</th>
                <th>Trạng thái</th>
                <th>Ghi chú</th>
              </tr>
            </thead>
            <tbody>
              {state.dataReviews.map((item) => (
                <tr key={item.id}>
                  <td>
                    <strong>{item.id}</strong>
                    {allowed && (
                      <Link
                        className="text-link"
                        to={`/reviewer/records/${item.id}`}
                      >
                        Mở bản ghi →
                      </Link>
                    )}
                  </td>
                  <td>{item.title}</td>
                  <td>
                    {allowed ? (
                      <input
                        aria-label={`Giá trị ${item.id}`}
                        value={item.value}
                        onChange={(event) =>
                          updateDataReview(item.id, {
                            value: event.target.value,
                          })
                        }
                      />
                    ) : (
                      item.value
                    )}
                  </td>
                  <td>
                    {allowed ? (
                      <select
                        aria-label={`Trạng thái ${item.id}`}
                        value={item.status}
                        onChange={(event) =>
                          updateDataReview(item.id, {
                            status: event.target.value as typeof item.status,
                          })
                        }
                      >
                        {Object.entries(reviewStatus).map(([value, label]) => (
                          <option key={value} value={value}>
                            {label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      reviewStatus[item.status]
                    )}
                  </td>
                  <td>
                    {allowed ? (
                      <input
                        aria-label={`Ghi chú ${item.id}`}
                        value={item.note}
                        onChange={(event) =>
                          updateDataReview(item.id, {
                            note: event.target.value,
                          })
                        }
                      />
                    ) : (
                      item.note || "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  );
}

export function StaffDirectoryPage() {
  const [staff, setStaff] = useState<StaffMember[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    accountApi.staff().then((rows) => active && setStaff(rows), (reason) => active && setError(
      reason instanceof Error ? reason.message : "Không tải được danh sách nhân sự"));
    return () => { active = false; };
  }, [attempt]);
  return (
    <>
      <PageHeading title="Nhân sự" />
      {error && (
        <Notice tone="warning">
          {error} <button className="text-button" onClick={() => setAttempt(attempt + 1)}>Thử lại</button>
        </Notice>
      )}
      {!staff && !error && <p role="status">Đang tải…</p>}
      {staff && (
        <Card className="table-card">
          <div className="table-wrapper">
            <table>
              <thead><tr><th>Họ tên</th><th>Email</th><th>Vai trò</th><th>Trạng thái</th></tr></thead>
              <tbody>
                {staff.map((row) => (
                  <tr key={row.id}>
                    <td><strong>{row.fullName}</strong></td>
                    <td>{row.email}</td>
                    <td>{row.roles.map((role) => roleLabel[role]).join(", ")}</td>
                    <td>{row.accountStatus === "active" ? "Đang hoạt động" : "Đã khóa"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}

function CreateAccount({ onClose, onCreated }: { onClose: () => void; onCreated: (accounts: AdminAccount[], id: string, password: string) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Modal title="Tạo tài khoản" onClose={onClose}>
      <form className="flow-form" onSubmit={async (event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        setBusy(true);
        setError("");
        try {
          const created = await accountApi.create({ email: String(data.get("email")).trim(), fullName: String(data.get("fullName")).trim(),
            roleCode: data.get("roleCode") as RoleCode });
          onCreated(created.accounts, created.id, created.temporaryPassword);
        } catch (reason) {
          setError(reason instanceof Error ? reason.message : "Không tạo được tài khoản");
          setBusy(false);
        }
      }}>
        <Field label="Họ và tên"><input required name="fullName" maxLength={200} pattern=".*\S.*" autoComplete="off" /></Field>
        <Field label="Email"><input required type="email" name="email" maxLength={200} autoComplete="off" /></Field>
        <Field label="Vai trò">
          <select name="roleCode">{grantable.map((role) => <option key={role} value={role}>{roleLabel[role]}</option>)}</select>
        </Field>
        {error && <p role="alert">{error}</p>}
        <div className="form-footer">
          <button type="button" className="button secondary" onClick={onClose}>Hủy</button>
          <button className="button" disabled={busy}>Tạo tài khoản</button>
        </div>
      </form>
    </Modal>
  );
}

function TemporaryPassword({ name, password, onClose }: { name: string; password: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Modal title="Mật khẩu tạm" onClose={onClose}>
      <p>Gửi riêng cho {name}. Mật khẩu này chỉ hiện một lần.</p>
      <p className="temporary-password"><code>{password}</code></p>
      <div className="form-footer">
        <button className="button secondary" onClick={() => navigator.clipboard.writeText(password).then(() => setCopied(true), () => setCopied(false))}>
          {copied ? "Đã sao chép" : "Sao chép"}
        </button>
        <button className="button" onClick={onClose}>Xong</button>
      </div>
    </Modal>
  );
}

/** Lock, unlock or reset the password of another account. */
function AccountActions({ account, onChanged, onPassword }: {
  account: AdminAccount; onChanged: (accounts: AdminAccount[]) => void; onPassword: (password: string) => void }) {
  const [asking, setAsking] = useState<"lock" | "reset" | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const locked = account.accountStatus === "locked";
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
      setAsking(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Không lưu được thay đổi");
    }
    setBusy(false);
  }
  const lock = () => run(async () => onChanged((await accountApi.lock(account.id, !locked)).accounts));
  const reset = () => run(async () => onPassword((await accountApi.resetPassword(account.id)).temporaryPassword));
  return (
    <div className="account-actions">
      <button className="button secondary" disabled={busy} onClick={() => (locked ? lock() : setAsking("lock"))}>
        {locked ? "Mở khóa" : "Khóa tài khoản"}
      </button>
      <button className="button secondary" disabled={busy} onClick={() => setAsking("reset")}>Cấp lại mật khẩu</button>
      {error && !asking && <p role="alert">{error}</p>}
      {asking && (
        <Modal title={asking === "lock" ? `Khóa ${account.fullName}?` : `Cấp lại mật khẩu cho ${account.fullName}?`} onClose={() => setAsking(null)}>
          <p>{asking === "lock" ? "Người này bị đăng xuất ngay và không đăng nhập được cho tới khi bạn mở khóa."
            : "Mật khẩu cũ hết hiệu lực và người này bị đăng xuất ngay."}</p>
          {error && <p role="alert">{error}</p>}
          <div className="form-footer">
            <button className="button secondary" onClick={() => setAsking(null)}>Hủy</button>
            <button className="button" disabled={busy} onClick={asking === "lock" ? lock : reset}>{asking === "lock" ? "Khóa" : "Cấp lại"}</button>
          </div>
        </Modal>
      )}
    </div>
  );
}

const grantable: RoleCode[] = [
  "patient",
  "hcp",
  "medical_reviewer",
  "admin",
  "technical_support",
];

type RoleCatalogItem = { code: RoleCode; permissions: string[] };

export function AdminAccounts() {
  const { state } = useDemo();
  const [directory, setDirectory] = useState<AdminAccount[]>([]);
  const [catalog, setCatalog] = useState<RoleCatalogItem[]>([]);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const [issued, setIssued] = useState<{ name: string; password: string } | null>(null);
  const [expiresAt, setExpiresAt] = useState("");

  const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => {
    setLoading(true);
    setError("");
    let cancelled = false;
    api<{ accounts: AdminAccount[]; roleCatalog: RoleCatalogItem[] }>(
      "/api/admin/accounts",
    )
      .then((body) => {
        if (cancelled) return;
        setDirectory(body.accounts);
        setCatalog(body.roleCatalog);
        setSelected((current) => current || body.accounts[0]?.id || "");
      })
      .catch((reason) => {
        if (!cancelled)
          setError(
            reason instanceof Error
              ? reason.message
              : "Không tải được danh sách tài khoản",
          );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const account = directory.find((item) => item.id === selected);
  const permissionHint = Object.fromEntries(
    catalog.map((item) => [item.code, item.permissions.join(" · ")]),
  );

  return (
    <>
      <PageHeading
        title="Tài khoản và vai trò"
        action={<button className="button" onClick={() => setCreating(true)}>Tạo tài khoản</button>}
      />
      {creating && (
        <CreateAccount onClose={() => setCreating(false)} onCreated={(accounts, id, password) => {
          setCreating(false);
          setDirectory(accounts);
          setSelected(id);
          setIssued({ name: accounts.find((item) => item.id === id)!.fullName, password });
        }} />
      )}
      {issued && <TemporaryPassword {...issued} onClose={() => setIssued(null)} />}
      {error && (
        <div className="load-error" role="alert">
          <p>{error}</p>
          <button
            className="button secondary"
            onClick={() => setReloadKey((n) => n + 1)}
          >
            Thử lại
          </button>
        </div>
      )}
      {loading && <p role="status">Đang tải tài khoản…</p>}
      <div className="workflow-grid">
        <Card className="table-card">
          <div className="table-wrapper">
            <table>
              <thead>
                <tr>
                  <th>Tài khoản</th>
                  <th>Email</th>
                  <th>Vai trò hiệu lực</th>
                </tr>
              </thead>
              <tbody>
                {directory.map((item) => (
                  <tr
                    key={item.id}
                    className={selected === item.id ? "selected-account" : ""}
                  >
                    <td>
                      <button
                        className="text-button"
                        aria-pressed={selected === item.id}
                        onClick={() => setSelected(item.id)}
                      >
                        <strong>{item.fullName}</strong>
                      </button>
                      <small>
                        {item.accountStatus === "active"
                          ? "Đang hoạt động"
                          : "Đã khóa"}
                      </small>
                    </td>
                    <td>{item.email}</td>
                    <td>
                      {item.roles.map((role) => roleLabel[role]).join(", ") ||
                        "Không có"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        {account && (
          <Card>
            <CardHeading icon={<Users />} title={account.fullName} />
            <p>{account.email}</p>
            {account.id !== state.accountId && (
              <AccountActions key={account.id} account={account} onChanged={setDirectory}
                onPassword={(password) => setIssued({ name: account.fullName, password })} />
            )}
            <Field
              label="Thời hạn cho lần cấp mới (tùy chọn)"
              hint="Để trống nếu không đặt thời hạn."
            >
              <input
                type="datetime-local"
                value={expiresAt}
                onChange={(event) => setExpiresAt(event.target.value)}
              />
            </Field>
            <div className="stack">
              {grantable.map((roleCode) => {
                const active = account.roles.includes(roleCode);
                const selfLock =
                  account.id === state.accountId &&
                  roleCode === "admin" &&
                  active;
                return (
                  <label className="settings-row" key={roleCode}>
                    <span>
                      <strong>{roleLabel[roleCode]}</strong>
                      <small>{permissionHint[roleCode]}</small>
                    </span>
                    <input
                      type="checkbox"
                      checked={active}
                      disabled={selfLock || saving}
                      aria-label={`${roleLabel[roleCode]} cho ${account.fullName}`}
                      onChange={async (event) => {
                        const granted = event.target.checked;
                        setSaving(true);
                        try {
                          const body = await api<{
                            accounts: AdminAccount[];
                          }>("/api/admin/role-grants", {
                            method: "POST",
                            credentials: "include",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                              userId: account.id,
                              roleCode,
                              granted,
                              expiresAt:
                                granted && expiresAt
                                  ? new Date(expiresAt).toISOString()
                                  : null,
                            }),
                          });
                          setError("");
                          setDirectory(body.accounts);
                        } catch (reason) {
                          setError(
                            reason instanceof Error
                              ? reason.message
                              : "Không lưu được vai trò",
                          );
                        } finally {
                          setSaving(false);
                        }
                      }}
                    />
                  </label>
                );
              })}
            </div>
            <p>
              <strong>Quyền truy cập hiện tại: </strong>
              {account.permissions.length
                ? account.permissions.join(", ")
                : "không có"}
            </p>
          </Card>
        )}
      </div>
    </>
  );
}

type ServerAudit = {
  id: number;
  actorName: string;
  actionCode: string;
  targetType: string;
  targetId: string;
  occurredAt: string;
};

export function AdminAudit() {
  const [events, setEvents] = useState<ServerAudit[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => {
    setLoading(true);
    setError("");
    let cancelled = false;
    api<{ events: ServerAudit[] }>("/api/admin/audit")
      .then((body) => {
        if (cancelled) return;
        setEvents(body.events);
      })
      .catch((reason) => {
        if (!cancelled)
          setError(
            reason instanceof Error ? reason.message : "Không tải được nhật ký",
          );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);
  return (
    <>
      <PageHeading
        title="Nhật ký bảo mật"
      />
      {error && (
        <div className="load-error" role="alert">
          <p>{error}</p>
          <button
            className="button secondary"
            onClick={() => setReloadKey((n) => n + 1)}
          >
            Thử lại
          </button>
        </div>
      )}
      {loading ? (
        <p role="status">Đang tải nhật ký…</p>
      ) : error ? null : !events.length ? (
        <Card>
          <CardHeading icon={<History />} title="Chưa có sự kiện" />
          <p>Nhật ký xuất hiện sau khi quản trị viên đổi vai trò.</p>
        </Card>
      ) : (
        <Card className="table-card">
          <div className="table-wrapper">
            <table>
              <thead>
                <tr>
                  <th>Thời điểm</th>
                  <th>Người thực hiện</th>
                  <th>Hành động</th>
                  <th>Đối tượng</th>
                </tr>
              </thead>
              <tbody>
                {events.map((event) => (
                  <tr key={event.id}>
                    <td>
                      {new Date(event.occurredAt).toLocaleString("vi-VN")}
                    </td>
                    <td>{event.actorName}</td>
                    <td>
                      <strong>{event.actionCode}</strong>
                    </td>
                    <td>
                      {event.targetType}
                      <small>{event.targetId}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}
