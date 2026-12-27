import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { buildKit } from "./kit";
import { isPaint, prepareAssetMaterial, wearsPaint } from "./parts";

const mat = (name: string, more: THREE.MeshPhysicalMaterialParameters = {}) => new THREE.MeshPhysicalMaterial({ name, color: "#aa0000", roughness: 0.25, metalness: 1, ...more });

describe("a real car's paint, glass and wheels", () => {
  it("lacquers the paint and leaves everything else as its maker made it", () => {
    expect(isPaint(mat("Paint 1 Carmine"))).toBe(true);
    expect(isPaint(mat("Painting"))).toBe(false);
    const paint = prepareAssetMaterial(mat("Paint 1 Carmine"), "studio", true) as THREE.MeshPhysicalMaterial;
    expect(paint.clearcoat).toBe(1);
    const rim = prepareAssetMaterial(mat("Rim2"), "studio", true) as THREE.MeshPhysicalMaterial;
    expect([rim.clearcoat, rim.roughness, rim.metalness]).toEqual([0, 0.25, 1]);
  });

  it("takes the colour asked for on the body only, not the trim, the rims or the shared file", () => {
    const src = mat("Paint 1 Carmine");
    const hex = (name: string) => prepareAssetMaterial(mat(name), "studio", true, "#0b3d91").color.getHexString();
    expect(prepareAssetMaterial(src, "studio", true, "#0b3d91").color.getHexString()).toBe("0b3d91");
    expect([hex("Paint 2 Carmine"), hex("Rim2")]).toEqual(["aa0000", "aa0000"]);
    expect(src.color.getHexString()).toBe("aa0000");
  });

  it("tints a car's windows and never a light bulb's glass", () => {
    const glass = () => mat("Glass", { color: "#ffffff", transmission: 1, metalness: 0 });
    expect(prepareAssetMaterial(glass(), "studio", true).color.getHexString()).toBe("0a0f14");
    expect(prepareAssetMaterial(glass(), "studio", false).color.getHexString()).toBe("ffffff");
    const car = new THREE.Group().add(new THREE.Mesh(new THREE.BoxGeometry(), mat("Paint 1 Carmine")));
    const bulb = new THREE.Group().add(new THREE.Mesh(new THREE.BoxGeometry(), glass()));
    expect([wearsPaint(car), wearsPaint(bulb)]).toEqual([true, false]);
  });

  it("finishes both faces of a wheel, inside its box", () => {
    const box = new THREE.Box3();
    for (const l of buildKit("wheel", [2, 2, 0.8], "z")!) box.union(new THREE.Box3().setFromBufferAttribute(l.geometry.getAttribute("position") as THREE.BufferAttribute));
    expect(box.max.z).toBeCloseTo(-box.min.z, 2);
    expect(Math.max(box.max.x, box.max.y)).toBeLessThan(1.02);
  });
});
