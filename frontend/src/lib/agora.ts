import AgoraRTC, { IAgoraRTCClient, IMicrophoneAudioTrack, ILocalVideoTrack, IAgoraRTCRemoteUser, IRemoteAudioTrack } from "agora-rtc-sdk-ng";
import { api } from "./api";

AgoraRTC.setLogLevel(3);

export type JoinInfo = { app_id: string; channel: string; uid: number; token: string; agent_uid: number; customer_uid: number;
  human_uid: number; avatar_uid?: number };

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
  // The AI's voice: when its face (Protoface avatar) is in the call, the face speaks, lip-synced; the plain voice plays
  // only while there is no face (not on, no credits, or its session ended), so the AI is never heard twice or not at all.
  const ai: { voice: IRemoteAudioTrack | null; face: IRemoteAudioTrack | null } = { voice: null, face: null };
  const routeAi = () => {
    if (ai.face) { ai.voice?.stop(); if (!ai.face.isPlaying) ai.face.play(); }
    else if (ai.voice && !ai.voice.isPlaying) ai.voice.play();
  };
  client.on("user-published", async (user, kind) => {
    if (kind !== "audio" && kind !== "video") return;
    await client.subscribe(user, kind);
    if (kind === "audio") {
      if (user.uid === info.avatar_uid) ai.face = user.audioTrack || null;
      else if (user.uid === info.agent_uid) ai.voice = user.audioTrack || null;
      else user.audioTrack?.play();
      routeAi();
    }
    onUser(user, kind, true);
  });
  client.on("user-unpublished", (user, kind) => {
    if (kind === "audio" && user.uid === info.avatar_uid) { ai.face = null; routeAi(); }
    if (kind === "audio" && user.uid === info.agent_uid) ai.voice = null;
    if (kind === "audio" || kind === "video") onUser(user, kind, false);
  });
  client.on("user-left", (user) => {          // left the call entirely (e.g. the face's session ended)
    if (user.uid === info.avatar_uid) { ai.face = null; routeAi(); }
    if (user.uid === info.agent_uid) ai.voice = null;
    onUser(user, "audio", false);
    onUser(user, "video", false);
  });
  await client.join(info.app_id, info.channel, info.token, info.uid);
  await client.publish(mic);
  return { client, mic, screen: null, info };
}

export async function startScreen(call: Call, onEnded: () => void): Promise<ILocalVideoTrack> {
  // The share picker opens on "Window" (the whole Chrome window: the AI sees every tab they switch to), and leaves
  // out this meeting tab itself; a shared tab gets Chrome's "share this tab instead" button.
  const t = await AgoraRTC.createScreenVideoTrack({
    encoderConfig: "1080p_1", optimizationMode: "detail",
    displaySurface: "window", selfBrowserSurface: "exclude", surfaceSwitching: "include",
  }, "disable");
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
