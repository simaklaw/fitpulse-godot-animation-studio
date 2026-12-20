shader_type spatial;
// FitPulse T7.50: lightweight skin shader for Godot 4.x inspired by matmadness/HumanShaders (MIT)
// and gamedev-skills/awesome-gamedev-agent-skills (Apache-2.0) text-driven shader_parameter pattern.
// Allows tuning skin tint/warmth/roughness directly in a .tres material without rebuilding GLB.
render_mode blend_mix, depth_draw_opaque, cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform vec4 skin_tint : source_color = vec4(1.0, 1.0, 1.0, 1.0);
uniform float roughness_value : hint_range(0.0, 1.0) = 0.50;
uniform float sss_strength : hint_range(0.0, 1.0) = 0.15;
uniform vec4 sss_tint : source_color = vec4(0.85, 0.35, 0.25, 1.0);
uniform bool use_vertex_color = true;

void fragment() {
    vec3 base = use_vertex_color ? COLOR.rgb : vec3(0.65, 0.41, 0.29);
    ALBEDO = base * skin_tint.rgb;
    ROUGHNESS = roughness_value;
    METALLIC = 0.0;
    SPECULAR = 0.35;
    // Subtle warm wrap/subsurface tint for skin softness in Godot 4 Forward+/Mobile
    RIM = sss_strength;
    RIM_TINT = 0.65;
    EMISSION = ALBEDO * sss_tint.rgb * (sss_strength * 0.08);
}
