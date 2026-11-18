import AgoraRTC, { IAgoraRTCClient, IMicrophoneAudioTrack, ILocalVideoTrack, IAgoraRTCRemoteUser } from "agora-rtc-sdk-ng";
import { api } from "./api";

AgoraRTC.setLogLevel(3);

export type JoinInfo = { app_id: string; channel: string; uid: number; token: string; agent_uid: number; customer_uid: number; human_uid: number };

export type Call = {
  client: IAgoraRTCClient;
  mic: IMicrophoneAudioTrack | null;
  screen: ILocalVideoTrack | null;
  info: JoinInfo;
};

export async function joinCall(sid: string, role: "customer" | "human",
  onUser: (u: IAgoraRTCRemoteUser, kind: "audio" | "video", joined: boolean) => void): Promise<Call> {
  let mic: IMicrophoneAudioTrack;
  try {
    mic = await AgoraRTC.createMicrophoneAudioTrack({ AEC: true, ANS: true, AGC: true });
  } catch (e: any) {
    throw new Error("Microphone blocked or missing. Allow microphone access in the browser and try again.");
  }
  const info = await api<JoinInfo>(`/api/sessions/${sid}/join?role=${role}`);
  const client = AgoraRTC.createClient({ mode: "rtc", codec: "vp8" });
  client.on("user-published", async (user, kind) => {
    if (kind !== "audio" && kind !== "video") return;
    await client.subscribe(user, kind);
    if (kind === "audio") user.audioTrack?.play();
    onUser(user, kind, true);
  });
  client.on("user-unpublished", (user, kind) => { if (kind === "audio" || kind === "video") onUser(user, kind, false); });
  await client.join(info.app_id, info.channel, info.token, info.uid);
  await client.publish(mic);
  return { client, mic, screen: null, info };
}

export async function startScreen(call: Call, onEnded: () => void): Promise<ILocalVideoTrack> {
  const t = await AgoraRTC.createScreenVideoTrack({ encoderConfig: "1080p_1", optimizationMode: "detail" }, "disable");
  const track = Array.isArray(t) ? t[0] : t;
  track.on("track-ended", onEnded);
  await call.client.publish(track);
  call.screen = track;
  return track;
}

export async function stopScreen(call: Call) {
  if (!call.screen) return;
  await call.client.unpublish(call.screen).catch(() => {});
  call.screen.close();
  call.screen = null;
}

export async function leaveCall(call: Call | null) {
  if (!call) return;
  call.screen?.close();
  call.mic?.close();
  await call.client.leave().catch(() => {});
}
