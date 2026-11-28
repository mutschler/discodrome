import { useEffect, useState } from "react";
import type { GuildInfo, PlayerState } from "../types";

interface Props {
  guild: GuildInfo;
  state: PlayerState | null;
  onJoin: (channelId: string) => void;
  onLeave: () => void;
}

export function VoiceControls({ guild, state, onJoin, onLeave }: Props) {
  const connectedId = state?.channel?.id ?? "";
  const [selected, setSelected] = useState(connectedId);

  // Follow the channel the bot is actually in, and fall back to the first one otherwise.
  // Depends on ids only, so the periodic reload of the server list does not reset the user's choice.
  const firstChannelId = guild.voice_channels[0]?.id ?? "";
  useEffect(() => {
    setSelected(connectedId || firstChannelId);
  }, [guild.id, connectedId, firstChannelId]);

  const connected = state?.connected ?? false;
  const alreadyThere = connected && selected === connectedId;

  return (
    <section className="panel voice">
      <label htmlFor="voice-channel">Voice channel</label>
      <div className="row">
        <select
          id="voice-channel"
          value={selected}
          onChange={(event) => setSelected(event.target.value)}
          disabled={guild.voice_channels.length === 0}
        >
          {guild.voice_channels.map((channel) => (
            <option key={channel.id} value={channel.id}>
              {channel.name}
              {channel.members > 0 ? ` (${channel.members})` : ""}
            </option>
          ))}
        </select>
        <button className="primary" disabled={!selected || alreadyThere} onClick={() => onJoin(selected)}>
          {connected ? "Move" : "Join"}
        </button>
        <button className="danger" disabled={!connected} onClick={onLeave}>
          Leave
        </button>
      </div>
    </section>
  );
}
