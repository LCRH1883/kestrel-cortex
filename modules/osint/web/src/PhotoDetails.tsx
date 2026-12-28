import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { EnvironmentOutlined } from "@caseorg/ui/icons";
import { Failure } from "./controls";
import { submit } from "./data";
import { originalsKey, originalsPath, type Anchor, type Original } from "./evidenceData";
import { newPlaceUrl } from "./placeData";

interface Photo {
  width: number; height: number; camera: string; lens: string; software: string; taken: string | null; changed: string | null;
  location: { latitude: number; longitude: number; altitude: number | null } | null;
}

export const isPhoto = (file: Original) => file.kind === "file" && /\.(jpe?g|png|tiff?|webp|hei[cf]|hif)$/i.test(file.filename);

/** The camera's own clock reading, never converted to this computer's time zone. */
function cameraTime(value: string) {
  const [, clock, offset] = /^(.{19})(.*)$/.exec(value) ?? [];
  const shown = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" }).format(new Date(clock ?? value));
  return offset ? `${shown} (UTC${offset})` : `${shown} (camera clock, time zone not stored)`;
}

export function PhotoDetails({ id, file, anchors }: { id: number; file: Original; anchors: Anchor[] }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const base = `${originalsPath(id)}/${file.id}`;
  const photo = useQuery({ queryKey: [...originalsKey(id), file.id, "photo"], retry: false,
    queryFn: ({ signal }) => api<Photo>(base + "/photo", { signal }) });
  const map = useMutation({
    // A place needs a citation. The position is part of the whole file, not of the visible picture.
    mutationFn: async () => anchors.find(anchor => anchor.kind === "file") ?? submit<Anchor>(base + "/anchors", "POST", { kind: "file" }),
    onSuccess: anchor => {
      void client.invalidateQueries({ queryKey: [...originalsKey(id), file.id, "anchors"] });
      const { location, camera, taken } = photo.data!;
      navigate(newPlaceUrl(id, { original: file.id, anchor: anchor.id }, { ...location!, note:
        `Position stored in ${file.filename}${camera && ` by ${camera}`}${taken ? `, taken ${cameraTime(taken)}` : ""}.` }));
    },
  });
  if (photo.isError) return <section className="text-section"><h2>Photo details</h2><Failure error={photo.error} /></section>;
  if (!photo.data) return null;
  const { camera, lens, software, taken, changed, location, width, height } = photo.data;
  const known = camera || lens || software || taken || changed || location;
  return <section className="text-section"><h2>Photo details</h2>
    {!known ? <p className="muted">No camera, date or location is stored in this image. Many apps remove these details when they send a photo.</p> : <>
      <dl className="detail-list">
        {taken && <><dt>Taken</dt><dd>{cameraTime(taken)}</dd></>}
        {changed && changed !== taken?.slice(0, 19) && <><dt>Last changed</dt><dd>{cameraTime(changed)}</dd></>}
        {camera && <><dt>Camera</dt><dd>{camera}</dd></>}
        {lens && <><dt>Lens</dt><dd>{lens}</dd></>}
        {software && <><dt>Software</dt><dd>{software}</dd></>}
        <dt>Size</dt><dd>{width.toLocaleString()} × {height.toLocaleString()} pixels</dd>
        {location && <><dt>Location</dt><dd>{location.latitude}°, {location.longitude}°
          {location.altitude !== null && ` · altitude ${location.altitude} m`}</dd></>}
      </dl>
      <p className="muted">These details come from inside the file. They can be wrong or edited, so check them against other evidence.</p>
      {location && <button type="button" className="secondary" disabled={map.isPending} onClick={() => map.mutate()}>
        <EnvironmentOutlined /> Add location to map</button>}
      {map.isError && <Failure error={map.error} />}
    </>}
  </section>;
}
