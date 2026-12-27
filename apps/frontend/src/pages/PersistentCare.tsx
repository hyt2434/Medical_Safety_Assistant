import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Badge, Card, Field, Notice, PageHeading } from "../components";
import {
  caseStatuses,
  caseTypes,
  checkNames,
  coverage,
  decisions,
  doseStatuses,
  findingTypes,
  severities,
  verifications,
  type Label,
} from "../careLabels";
import { gapReasons } from "../SafetyResults";
import { api, ApiError, hcpApi, historyApi, remindersApi } from "../api";
import {
  announceDoseChange,
  askForNotifications,
  onDoseChange,
} from "../doseAlerts";
import type {
  HcpRecord,
  HcpProvider,
  HistoryItem,
  MedicationSchedule,
  DoseOccurrence,
  Adherence,
} from "../api";
export function useCareMode(authStatus: string) {
  const [mode, setMode] = useState<"loading" | "live" | "preview">(
    authStatus === "ready" ? "loading" : "preview",
  );
  useEffect(() => {
    let active = true;
    if (authStatus !== "ready") {
      setMode("preview");
      return;
    }
    setMode("loading");
    api<{ preview: boolean }>("/api/v1/hcp/capabilities")
      .then((r) => {
        if (active) setMode(r.preview === true ? "preview" : "live");
      })
      .catch(() => {
        if (active) setMode("live");
      });
    return () => {
      active = false;
    };
  }, [authStatus]);
  return mode;
}
const message = (e: unknown) =>
  e instanceof Error ? e.message : "Không thể tải dữ liệu";

function parseTimes(text: string) {
  const times = text
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
  if (
    !times.length ||
    times.some((t) => !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(t))
  )
    throw new Error("Giờ dùng phải có định dạng HH:MM (00:00–23:59).");
  return times;
}

function Status({
  of,
  code,
}: {
  of: Record<string, Label>;
  code?: string | null;
}) {
  if (!code) return null;
  const { label, tone } = of[code] ?? {
    label: "Chưa rõ trạng thái",
    tone: "neutral" as const,
  };
  return <Badge tone={tone}>{label}</Badge>;
}
function ScheduleFacts({
  schedule: { schedule_details: details, timezone },
}: {
  schedule: MedicationSchedule;
}) {
  return (
    <>
      <p>Liều: {details.dose_raw}</p>
      <p>
        Giờ dùng: {details.times.join(", ")}
        {timezone !== "Asia/Ho_Chi_Minh" && ` (múi giờ ${timezone})`}
      </p>
    </>
  );
}

export function SendToHcp({
  schedule,
  assessmentId,
  onSent,
}: {
  schedule?: MedicationSchedule;
  assessmentId?: string;
  onSent: () => void;
}) {
  const [providers, setProviders] = useState<HcpProvider[]>([]),
    [provider, setProvider] = useState(""),
    [consent, setConsent] = useState(false),
    [times, setTimes] = useState(
      schedule?.schedule_details.times.join(", ") ?? "",
    ),
    [dose, setDose] = useState(schedule?.schedule_details.dose_raw ?? ""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    hcpApi
      .providers()
      .then((p) => {
        if (active) setProviders(p);
      })
      .catch((e) => {
        if (active) setError(message(e));
      });
    return () => {
      active = false;
    };
  }, []);
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError("");
        try {
          await hcpApi.create({
            kind: schedule ? "SCHEDULE" : "SAFETY",
            ...(schedule && {
              schedule_id: schedule.id,
              times: parseTimes(times),
              dose_raw: dose,
            }),
            assessment_id: assessmentId,
            hcp_id: provider,
            consent: true,
          });
          onSent();
        } catch (e) {
          setError(message(e));
        } finally {
          setBusy(false);
        }
      }}
    >
      {schedule && (
        <>
          <Field label="Giờ dùng đề xuất (HH:MM, phân cách bằng dấu phẩy)">
            <input
              required
              value={times}
              onChange={(e) => setTimes(e.target.value)}
            />
          </Field>
          <Field label="Liều đề xuất">
            <input
              required
              maxLength={500}
              value={dose}
              onChange={(e) => setDose(e.target.value)}
            />
          </Field>
        </>
      )}
      <Field label="Chuyên gia nhận ca">
        <select
          required
          value={provider}
          onChange={(e) => setProvider(e.target.value)}
        >
          <option value="">Chọn chuyên gia</option>
          {providers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.full_name}
            </option>
          ))}
        </select>
      </Field>
      {!providers.length && <p>Chưa có chuyên gia khả dụng.</p>}
      <label className="check-label">
        <input
          type="checkbox"
          required
          checked={consent}
          onChange={(e) => setConsent(e.target.checked)}
        />
        Tôi đồng ý chia sẻ thông tin thuốc, lịch dùng và đánh giá trong ca này
        với chuyên gia đã chọn.
      </label>
      <button className="button" disabled={busy || !consent || !provider}>
        Gửi ca cho chuyên gia
      </button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
export function LiveHcpQueue({ assessment = false }: { assessment?: boolean }) {
  const [rows, setRows] = useState<HcpRecord[] | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    hcpApi
      .cases()
      .then((r) => {
        if (active) setRows(r);
      })
      .catch((e) => {
        if (active) setError(message(e));
      });
    return () => {
      active = false;
    };
  }, []);
  const visibleRows = rows?.filter(
    (r) => !assessment || r.case_type === "SAFETY",
  );
  return (
    <div className="stack">
      <PageHeading title="Hàng đợi chuyên gia" />
      {error && <Notice tone="warning">{error}</Notice>}
      {!rows && !error && <p role="status">Đang tải ca…</p>}
      {visibleRows?.length === 0 && <p>Chưa có ca được phân công.</p>}
      {visibleRows?.map((r) => (
        <Card key={r.id}>
          <h2>{caseTypes[r.case_type]}</h2>
          <p>Gửi lúc {new Date(r.created_at).toLocaleString("vi-VN")}</p>
          <p>
            <Status of={caseStatuses} code={r.status} />{" "}
            <Status of={decisions} code={r.latest_outcome?.decision} />
          </p>
          <Link className="button" to={"/hcp/case/" + r.id}>
            Mở ca
          </Link>
        </Card>
      ))}
    </div>
  );
}
export function LiveHcpCase() {
  const { id } = useParams();
  const [row, setRow] = useState<HcpRecord | null>(null),
    [error, setError] = useState(""),
    [text, setText] = useState(""),
    [notes, setNotes] = useState(""),
    [decision, setDecision] = useState("CHANGES_REQUESTED"),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    if (id)
      hcpApi
        .detail(id)
        .then((r) => {
          if (active) setRow(r);
        })
        .catch((e) => {
          if (active) setError(message(e));
        });
    return () => {
      active = false;
    };
  }, [id]);
  async function action(review: boolean) {
    if (!id) return;
    setBusy(true);
    setError("");
    try {
      if (review) await hcpApi.review(id, decision, notes);
      else {
        await hcpApi.message(id, text);
        setText("");
      }
      setRow(await hcpApi.detail(id));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack">
      <PageHeading title="Chi tiết ca chuyên gia" />
      {error && <Notice tone="warning">{error}</Notice>}
      {!row && !error && <p role="status">Đang tải ca…</p>}
      {row && (
        <>
          <Card>
            <h2>{caseTypes[row.case_type]}</h2>
            <p>
              <Status of={caseStatuses} code={row.status} />
            </p>
            {row.schedule && (
              <>
                <h3>{row.schedule.name}</h3>
                <ScheduleFacts schedule={row.schedule} />
              </>
            )}
            {!!row.medications?.length && <h3>Thuốc trong ca</h3>}
            {row.medications?.map((m) => (
              <p key={m.id}>
                {[m.medication_fields.name_raw, m.medication_fields.dose_raw]
                  .filter(Boolean)
                  .join(": ")}
              </p>
            ))}
            {row.assessment && (
              <>
                <h3>Đánh giá của hệ thống</h3>
                {row.findings?.map((f) => (
                  <p key={f.id}>
                    <Status of={severities} code={f.severity} />{" "}
                    {findingTypes[f.finding_type] ?? "Cần xem lại"}:{" "}
                    {f.medicines
                      .map((name) => name || "thuốc chưa rõ tên")
                      .join(" và ")}
                  </p>
                ))}
                {row.assessment.execution_status !== "COMPLETED" && (
                  <p>Lần kiểm tra chưa hoàn tất.</p>
                )}
                {Object.entries(row.assessment.check_results).map(
                  ([key, value]) => {
                    if (!value || typeof value !== "object") return null;
                    const check = value as {
                      coverage?: string;
                      limitations?: string[];
                    };
                    return (
                      <div key={key}>
                        <h4>{checkNames[key] ?? "Kiểm tra khác"}</h4>
                        <p>
                          {coverage[check.coverage || ""] ??
                            "Phạm vi đánh giá chưa đầy đủ"}
                        </p>
                        {check.limitations?.map((text, index) => (
                          <p key={index}>{gapReasons[text] ?? text}</p>
                        ))}
                      </div>
                    );
                  },
                )}
              </>
            )}
          </Card>
          <Card>
            <h2>Trao đổi trong ca</h2>
            {row.messages?.map((m) => (
              <p key={m.id}>
                {m.content}{" "}
                <small>{new Date(m.sent_at).toLocaleString("vi-VN")}</small>
              </p>
            ))}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void action(false);
              }}
            >
              <Field label="Tin nhắn">
                <textarea
                  required
                  maxLength={5000}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                />
              </Field>
              <button className="button" disabled={busy || !text.trim()}>
                Gửi tin nhắn
              </button>
            </form>
          </Card>
          <Card>
            <h2>Kết quả rà soát</h2>
            {row.outcomes?.map((o) => (
              <p key={o.id}>
                <Status of={decisions} code={o.decision} /> {o.notes}
              </p>
            ))}
            {["OPEN", "IN_REVIEW"].includes(row.status) &&
              !row.outcomes?.length && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    void action(true);
                  }}
                >
                  <Field label="Quyết định">
                    <select
                      value={decision}
                      onChange={(e) => setDecision(e.target.value)}
                    >
                      <option value="CHANGES_REQUESTED">Cần chỉnh sửa</option>
                      <option value="APPROVED">Đồng ý</option>
                      <option value="REJECTED">Không đồng ý</option>
                    </select>
                  </Field>
                  <Field label="Nhận định chuyên môn">
                    <textarea
                      required
                      maxLength={5000}
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                    />
                  </Field>
                  <button className="button" disabled={busy || !notes.trim()}>
                    Lưu kết quả rà soát
                  </button>
                </form>
              )}
          </Card>
        </>
      )}
    </div>
  );
}
function Doses({
  rows,
  busy,
  onDose,
}: {
  rows: DoseOccurrence[];
  busy: boolean;
  onDose: (d: DoseOccurrence, s: string) => void;
}) {
  return (
    <>
      {rows.length === 0 && (
        <p>Chưa có liều dùng trong khoảng thời gian này.</p>
      )}
      {rows.map((d) => (
        <div className="list-row" key={d.schedule_id + d.scheduled_for}>
          <div>
            <strong>{d.name}</strong>
            <p>
              {d.time}, ngày{" "}
              {new Date(d.scheduled_for).toLocaleDateString("vi-VN")}
            </p>
            <Status of={doseStatuses} code={d.status} />
          </div>
          <div className="actions">
            {[
              ["TAKEN", "Đã uống"],
              ["SKIPPED", "Bỏ qua"],
              ["MISSED", "Đã quên"],
            ].map(([s, label]) => (
              <button
                className="button secondary"
                key={s}
                disabled={busy || !d.due || d.status === s}
                onClick={() => onDose(d, s)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      ))}
    </>
  );
}
export function LiveReminders({ history = false }: { history?: boolean }) {
  const [schedules, setSchedules] = useState<MedicationSchedule[]>([]),
    [doses, setDoses] = useState<DoseOccurrence[]>([]),
    [cases, setCases] = useState<HcpRecord[]>([]),
    [stats, setStats] = useState<Adherence | null>(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [share, setShare] = useState<string | null>(null),
    [medicine, setMedicine] = useState(""),
    [busy, setBusy] = useState(false),
    [loading, setLoading] = useState(true);
  const medicines = [...new Set(doses.map((d) => d.name))].sort((a, b) =>
    a.localeCompare(b, "vi"),
  );
  const chosen = medicines.includes(medicine) ? medicine : "";
  const load = () =>
    Promise.all([
      remindersApi.schedules(),
      history ? remindersApi.history() : remindersApi.today(),
      hcpApi.cases(true),
      remindersApi.adherence(),
    ]);
  function apply([s, d, c, a]: Awaited<ReturnType<typeof load>>) {
    setSchedules(s);
    setDoses(d);
    setCases(c);
    setStats(a);
    setLoading(false);
  }
  async function refresh() {
    apply(await load());
  }
  useEffect(() => {
    let active = true;
    const update = () => {
      void load()
        .then((r) => {
          if (active) apply(r);
        })
        .catch((e) => {
          if (active) {
            setError(message(e));
            setLoading(false);
          }
        });
    };
    update();
    const timer = window.setInterval(update, 60000);
    const stop = onDoseChange(update);
    return () => {
      active = false;
      stop();
      window.clearInterval(timer);
    };
  }, [history]);
  async function action(
    fn: () => Promise<unknown>,
    schedule?: MedicationSchedule,
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      await refresh();
      announceDoseChange();
    } catch (e) {
      if (
        e instanceof ApiError &&
        e.code === "HCP_REVIEW_REQUIRED" &&
        schedule
      ) {
        if (!schedule.pending_proposal) setShare(schedule.id);
        setNotice(
          schedule.pending_proposal
            ? "Lịch đề xuất đang chờ chuyên gia rà soát, chưa thể bật nhắc."
            : "Lịch này cần chuyên gia phê duyệt trước khi bật nhắc.",
        );
      } else setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack">
      <PageHeading title={history ? "Lịch sử dùng thuốc" : "Nhắc dùng thuốc"} />
      {error && <Notice tone="warning">{error}</Notice>}
      {notice && <p role="status">{notice}</p>}
      {loading && <p role="status">Đang tải lịch…</p>}
      {stats && (
        <Card>
          <h2>Tuân thủ 7 ngày</h2>
          <p>
            {stats.rate === null
              ? "Chưa có dữ liệu"
              : `Đã uống ${stats.taken} / ${stats.total_due} liều đến hạn (${Math.round(stats.rate * 100)}%)`}
          </p>
        </Card>
      )}
      <Card>
        <h2>{history ? "Liều dùng 7 ngày" : "Liều dùng hôm nay"}</h2>
        {history && medicines.length > 1 && (
          <Field label="Thuốc">
            <select
              value={chosen}
              onChange={(e) => setMedicine(e.target.value)}
            >
              <option value="">Tất cả thuốc</option>
              {medicines.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </Field>
        )}
        <Doses
          rows={chosen ? doses.filter((d) => d.name === chosen) : doses}
          busy={busy}
          onDose={(d, s) => void action(() => remindersApi.dose(d, s))}
        />
      </Card>
      {!history && (
        <>
          <div className="actions">
            <Link className="button" to="/reminders/new">
              Tạo lịch dùng thuốc
            </Link>
          </div>
          {schedules.map((s) => {
            const proposal = s.pending_proposal || s;
            const canSend =
              (!s.pending_proposal &&
                proposal.verification_status !== "UNVERIFIED") ||
              ["REJECTED", "CHANGES_REQUESTED"].includes(
                proposal.review_decision || "",
              );
            return (
              <Card key={s.id}>
                <h2>{s.name}</h2>
                <ScheduleFacts schedule={s} />
                <p>
                  <Status of={verifications} code={s.verification_status} />{" "}
                  {s.verification_status === "UNVERIFIED" && (
                    <Status of={decisions} code={s.review_decision} />
                  )}
                </p>
                {s.pending_proposal && (
                  <section aria-label="Lịch đề xuất">
                    <h3>Lịch đề xuất đang chờ</h3>
                    <ScheduleFacts schedule={proposal} />
                    <p>
                      {proposal.review_decision ? (
                        <Status
                          of={decisions}
                          code={proposal.review_decision}
                        />
                      ) : (
                        <Badge tone="warning">Chờ rà soát</Badge>
                      )}
                    </p>
                  </section>
                )}
                <div className="actions">
                  {s.verification_status !== "UNVERIFIED" && (
                    <button
                      className="button"
                      disabled={busy}
                      onClick={() => {
                        if (!s.reminder_enabled) void askForNotifications();
                        void action(
                          () =>
                            remindersApi.reminder(s.id, !s.reminder_enabled),
                          s,
                        );
                      }}
                    >
                      {s.reminder_enabled ? "Tắt nhắc" : "Bật nhắc"}
                    </button>
                  )}
                  {proposal.review_decision === "APPROVED" &&
                    proposal.verification_status === "UNVERIFIED" && (
                      <button
                        className="button"
                        disabled={busy}
                        onClick={() =>
                          void action(() => remindersApi.activate(proposal.id))
                        }
                      >
                        Kích hoạt lịch đã duyệt
                      </button>
                    )}
                  {canSend && (
                    <button
                      className="button secondary"
                      disabled={busy}
                      onClick={() => setShare(proposal.id)}
                    >
                      Gửi chuyên gia
                    </button>
                  )}
                </div>
                {share === proposal.id && (
                  <SendToHcp
                    schedule={proposal}
                    onSent={() => {
                      setShare(null);
                      setNotice("Đã gửi ca. Chờ kết quả rà soát.");
                      void refresh().catch((e) => setError(message(e)));
                    }}
                  />
                )}
              </Card>
            );
          })}
          <Card>
            <h2>Ca đã gửi</h2>
            {cases.length === 0 && <p>Chưa gửi ca nào.</p>}
            {cases.map((c) => (
              <PatientCase
                key={c.id}
                row={c}
                busy={busy}
                onWithdraw={() => void action(() => hcpApi.withdraw(c.id))}
              />
            ))}
          </Card>
        </>
      )}
    </div>
  );
}
function PatientCase({
  row,
  busy: listBusy,
  onWithdraw,
}: {
  row: HcpRecord;
  busy: boolean;
  onWithdraw: () => void;
}) {
  const [detail, setDetail] = useState<HcpRecord | null>(null),
    [text, setText] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function open() {
    try {
      setDetail(await hcpApi.detail(row.id));
    } catch (e) {
      setError(message(e));
    }
  }
  return (
    <section>
      <h3>{caseTypes[row.case_type]}</h3>
      <p>
        <Status of={caseStatuses} code={row.status} />{" "}
        <Status of={decisions} code={row.latest_outcome?.decision} />
      </p>
      <p>{row.latest_outcome?.notes}</p>
      <div className="actions">
        <button className="button secondary" onClick={() => void open()}>
          Xem trao đổi
        </button>
        {!row.latest_outcome &&
          !["CLOSED", "CANCELLED"].includes(row.status) && (
            <button
              className="button secondary"
              disabled={listBusy}
              onClick={onWithdraw}
            >
              Rút yêu cầu
            </button>
          )}
      </div>
      {error && <p role="alert">{error}</p>}
      {detail && (
        <>
          {detail.messages?.map((m) => (
            <p key={m.id}>{m.content}</p>
          ))}
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              try {
                await hcpApi.message(row.id, text);
                setText("");
                await open();
              } catch (e) {
                setError(message(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            <Field label="Tin nhắn cho chuyên gia">
              <textarea
                required
                maxLength={5000}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </Field>
            <button className="button" disabled={busy || !text.trim()}>
              Gửi tin nhắn
            </button>
          </form>
        </>
      )}
    </section>
  );
}
/** Send the latest finished safety check to a clinician. */
export function LiveReviewRequest() {
  const navigate = useNavigate();
  const [check, setCheck] = useState<HistoryItem | null | undefined>(),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    historyApi
      .list({ kind: "ASSESSMENT" })
      .then(({ items }) => {
        if (active)
          setCheck(items.find((i) => i.status === "COMPLETED") ?? null);
      })
      .catch((e) => {
        if (active) setError(message(e));
      });
    return () => {
      active = false;
    };
  }, []);
  return (
    <div className="stack">
      <PageHeading title="Yêu cầu chuyên gia" />
      {error && <Notice tone="warning">{error}</Notice>}
      {check === undefined && !error && <p role="status">Đang tải…</p>}
      {check === null && (
        <Card>
          <h2>Chưa có kết quả đánh giá</h2>
          <p>Xác nhận thuốc và đánh giá an toàn trước khi gửi chuyên gia.</p>
          <Link className="button" to="/intake">
            Nhập toa thuốc
          </Link>
        </Card>
      )}
      {check && (
        <Card>
          <h2>Kết quả đánh giá gần nhất</h2>
          <p>{new Date(check.at).toLocaleString("vi-VN")}</p>
          <p>{check.names.join(", ")}</p>
          {check.outdated && (
            <Notice tone="warning">
              Danh sách thuốc đã thay đổi sau lần đánh giá này. Hãy đánh giá lại
              trước khi gửi.
            </Notice>
          )}
          <SendToHcp
            assessmentId={check.id}
            onSent={() => navigate("/review-tracking")}
          />
        </Card>
      )}
    </div>
  );
}
export function LiveReviewTracking() {
  const [cases, setCases] = useState<HcpRecord[] | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    hcpApi
      .cases(true)
      .then((rows) => {
        if (active) setCases(rows);
      })
      .catch((e) => {
        if (active) setError(message(e));
      });
    return () => {
      active = false;
    };
  }, []);
  async function withdraw(id: string) {
    setBusy(true);
    setError("");
    try {
      await hcpApi.withdraw(id);
      setCases(await hcpApi.cases(true));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack">
      <PageHeading title="Theo dõi yêu cầu" />
      {error && <Notice tone="warning">{error}</Notice>}
      {!cases && !error && <p role="status">Đang tải…</p>}
      {cases && (
        <Card>
          <h2>Ca đã gửi</h2>
          {cases.length === 0 && <p>Chưa gửi ca nào.</p>}
          {cases.map((c) => (
            <PatientCase
              key={c.id}
              row={c}
              busy={busy}
              onWithdraw={() => void withdraw(c.id)}
            />
          ))}
        </Card>
      )}
    </div>
  );
}
export function LiveDoseHistory() {
  return <LiveReminders history />;
}
export function LiveReminderEditor() {
  const navigate = useNavigate();
  const [entries, setEntries] = useState<
      Awaited<ReturnType<typeof remindersApi.entries>>
    >([]),
    [entry, setEntry] = useState(""),
    [times, setTimes] = useState("08:00"),
    [dose, setDose] = useState(""),
    [zone, setZone] = useState("Asia/Ho_Chi_Minh"),
    [confirm, setConfirm] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    remindersApi
      .entries()
      .then((e) => {
        if (active) setEntries(e);
      })
      .catch((e) => {
        if (active) setError(message(e));
      });
    return () => {
      active = false;
    };
  }, []);
  return (
    <>
      <PageHeading title="Tạo lịch dùng thuốc" />
      <Card>
        <Notice>
          Chép đúng liều và giờ đã xác nhận trên toa. Lịch mới cần đánh giá an
          toàn trước khi bật nhắc.
        </Notice>
        {error && <p role="alert">{error}</p>}
        {!entries.length && (
          <p>Chưa có thuốc đã xác nhận. Hãy hoàn tất nhập thuốc trước.</p>
        )}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            try {
              await remindersApi.create({
                entry_version_id: entry,
                times: parseTimes(times),
                dose_raw: dose,
                timezone: zone,
                confirm: true,
              });
              navigate("/reminders");
            } catch (e) {
              setError(message(e));
            } finally {
              setBusy(false);
            }
          }}
        >
          <Field label="Thuốc đã xác nhận">
            <select
              required
              value={entry}
              onChange={(e) => {
                setEntry(e.target.value);
                const med = entries.find((m) => m.id === e.target.value);
                setDose(med?.medication_fields.dose_raw || "");
              }}
            >
              <option value="">Chọn thuốc</option>
              {entries.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Giờ dùng (HH:MM, phân cách bằng dấu phẩy)">
            <input
              required
              value={times}
              onChange={(e) => setTimes(e.target.value)}
            />
          </Field>
          <Field label="Liều trên toa">
            <input
              required
              value={dose}
              onChange={(e) => setDose(e.target.value)}
            />
          </Field>
          <Field label="Múi giờ">
            <input
              required
              value={zone}
              onChange={(e) => setZone(e.target.value)}
            />
          </Field>
          <label className="check-label">
            <input
              type="checkbox"
              required
              checked={confirm}
              onChange={(e) => setConfirm(e.target.checked)}
            />
            Tôi xác nhận lịch này đúng với chỉ dẫn đã nhập.
          </label>
          <button className="button" disabled={busy || !entry || !confirm}>
            Lưu lịch dùng thuốc
          </button>
        </form>
      </Card>
    </>
  );
}
