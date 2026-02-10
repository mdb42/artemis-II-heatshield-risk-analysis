"""
coupled_risk.py — Coupled risk surface visualization for Artemis II heat shield.

Builds the two-dimensional risk surface over:
    - Entry flight path angle γ (horizontal axis)
    - Char permeability k (vertical axis)

and overlays:
    - Π contours showing where venting stress crosses thresholds
    - The approximate lofting boundary region
    - 3σ FPA dispersion bands at candidate nominal entry angles

The goal is to make the STRUCTURE of the coupled risk visible:
    - Where are the cliffs?
    - Which parameter dominates?
    - How do the two hazards (venting failure, loft/skip) interact?

IMPORTANT: The absolute position of contours depends on normalization
choices (k_ref) and model limitations. Read the plots for their SHAPE
(where gradients are steepest) not their absolute values.

Usage:
    python models/coupled_risk.py

    Produces figures in figures/.

Requires: pi_framework.py in the same directory.
"""

import numpy as np
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_framework import (
    EntrySimulator, VentingAnalysis, setup_figures_dir
)


def build_pi_grid(simulator, venting, gammas, ks):
    """
    Compute Π over a 2D grid of (γ, k) values.

    Uses the constant-γ model for each entry angle, then evaluates
    normalized Π at each permeability.

    Parameters
    ----------
    simulator : EntrySimulator
    venting : VentingAnalysis (must be pre-calibrated)
    gammas : 1D array of flight path angles [degrees]
    ks : 1D array of permeabilities [m²]

    Returns
    -------
    Pi_grid : 2D array, shape (len(ks), len(gammas))
        Normalized Π values. Rows = permeability, columns = FPA.
    P_weighted_grid : 2D array
        Gas-generation-weighted pressure at each γ (same for all k).
    t_active_grid : 2D array
        Active heating duration at each γ.
    """
    n_k = len(ks)
    n_g = len(gammas)

    Pi_grid = np.zeros((n_k, n_g))
    P_weighted = np.zeros(n_g)
    t_active = np.zeros(n_g)

    for j, g in enumerate(gammas):
        traj = simulator.simulate_constant_gamma(g)
        metrics = venting.compute_metrics(traj)
        P_weighted[j] = metrics['P_weighted']
        t_active[j] = metrics['t_active']

        # Π at each k value. Since Π ∝ 1/k and the trajectory-dependent
        # part is the same for all k at this γ, we can compute efficiently:
        for i, k in enumerate(ks):
            Pi_grid[i, j] = venting.compute_pi(traj, k)

    # Tile the 1D arrays to match grid shape for convenience
    P_grid = np.tile(P_weighted, (n_k, 1))
    t_grid = np.tile(t_active, (n_k, 1))

    return Pi_grid, P_grid, t_grid


def compute_risk_index(Pi_grid, gammas, gamma_loft=-5.8, loft_sharpness=0.05,
                       pi_sigmoid_steepness=3.0):
    """
    Compute a combined risk index from two independent hazards.

    Hazard 1: Venting failure (Π too large)
        Mapped to probability via sigmoid on log₁₀(Π).
        r_pi = σ(a × log₁₀(Π)), where σ is logistic function.
        At Π = 1: r_pi = 0.5 (by construction).

    Hazard 2: Loft/skip regime (γ too shallow)
        Modeled as a sigmoid step function at the lofting boundary.
        r_loft = σ((γ - γ_loft) / w)
        This is a PROXY: the real boundary depends on lift/guidance,
        not just γ. The sigmoid width represents uncertainty in the
        boundary location.

    Combined risk (independent hazards, union formula):
        risk = 1 - (1 - r_pi)(1 - r_loft)

    This means EITHER hazard alone is sufficient for high risk.

    Parameters
    ----------
    Pi_grid : 2D array of Π values
    gammas : 1D array of γ values [degrees]
    gamma_loft : float
        Nominal lofting boundary [degrees]. Default -5.8°
        (middle of the published -5.4° to -6.2° range).
    loft_sharpness : float
        Width of sigmoid transition [degrees]. Default 0.05°
        gives a sharp ~0.1° transition.
    pi_sigmoid_steepness : float
        Steepness of the Π→risk mapping. Default 3.0 gives a
        transition from 0.1 to 0.9 risk over roughly one decade of Π
        centered at Π = 1.

    Returns
    -------
    risk : 2D array, same shape as Pi_grid. Values in [0, 1].
    r_pi : 2D array, venting risk component.
    r_loft : 2D array, loft risk component (same across all k).
    """
    # Venting risk: sigmoid on log₁₀(Π)
    # Clamp Π to avoid log of zero/negative
    Pi_safe = np.clip(Pi_grid, 1e-30, None)
    log_Pi = np.log10(Pi_safe)
    r_pi = 1.0 / (1.0 + np.exp(-pi_sigmoid_steepness * log_Pi))

    # Loft risk: sigmoid in γ
    # r_loft increases as γ → shallower (less negative)
    r_loft_1d = 1.0 / (1.0 + np.exp(-(gammas - gamma_loft) / loft_sharpness))
    r_loft = np.tile(r_loft_1d, (Pi_grid.shape[0], 1))

    # Union of independent hazards
    risk = 1.0 - (1.0 - r_pi) * (1.0 - r_loft)

    return risk, r_pi, r_loft


def main():
    fig_dir = setup_figures_dir()

    # --- Setup ---
    sim = EntrySimulator()
    va = VentingAnalysis()

    # Calibrate: Π = 1 at γ = -6.5°, k = 3e-11 m²
    k_ref = 3e-11
    gamma_ref = -6.5
    traj_ref = sim.simulate_constant_gamma(gamma_ref)
    va.calibrate(traj_ref, k_ref)

    # Grid definition
    gammas = np.linspace(-7.5, -5.2, 140)
    ks = np.logspace(-12, -9.5, 120)  # m² (very impermeable → very permeable)
    log_ks = np.log10(ks)

    print("Building Π(γ, k) grid...")
    Pi_grid, P_grid, t_grid = build_pi_grid(sim, va, gammas, ks)

    # Lofting boundary: use middle of published range as nominal,
    # with the full range shown as shaded region
    gamma_loft_nominal = -5.8  # Middle of -5.4 to -6.2 range
    gamma_loft_shallow = -5.4  # Shallowest published boundary
    gamma_loft_steep = -6.2    # Steepest published boundary

    risk, r_pi, r_loft = compute_risk_index(
        Pi_grid, gammas, gamma_loft=gamma_loft_nominal
    )

    # ==================================================================
    # Figure 1: Π(γ, k) Contour Plot
    # ==================================================================

    fig1, ax1 = plt.subplots(figsize=(11, 7))

    # Color-filled contours of log₁₀(Π)
    log_Pi = np.log10(np.clip(Pi_grid, 1e-30, None))
    levels_fill = np.linspace(-2, 2, 40)
    cf = ax1.contourf(gammas, log_ks, log_Pi, levels=levels_fill,
                       cmap='RdYlBu_r', extend='both')

    # Labeled contour lines at Π = 0.1, 0.3, 1, 3, 10
    pi_levels = [0.1, 0.3, 1.0, 3.0, 10.0]
    cs = ax1.contour(gammas, log_ks, Pi_grid, levels=pi_levels,
                      colors='black', linewidths=[1, 1, 2.5, 1, 1])
    fmt = {v: f"Π={v:g}" for v in pi_levels}
    ax1.clabel(cs, fmt=fmt, inline=True, fontsize=10)

    # Lofting boundary region (shaded band)
    ax1.axvspan(gamma_loft_steep, gamma_loft_shallow, alpha=0.15,
                color='red', label='Published lofting boundary range')

    # Reference point
    ax1.plot(gamma_ref, np.log10(k_ref), 'w*', markersize=14, zorder=5,
             markeredgecolor='black', markeredgewidth=1)
    ax1.annotate("Π = 1\ncalibration", xy=(gamma_ref, np.log10(k_ref)),
                 xytext=(gamma_ref - 0.6, np.log10(k_ref) + 0.4),
                 fontsize=9, color='white', fontweight='bold',
                 arrowprops=dict(arrowstyle='->', color='white', lw=1.5))

    # Formatting
    cbar = fig1.colorbar(cf, ax=ax1, label="log₁₀(Π)")
    ax1.set_xlabel("Entry Flight Path Angle γ [deg]  (← steeper | shallower →)",
                    fontsize=11)
    ax1.set_ylabel("log₁₀(Permeability k) [m²]\n(← less permeable | more permeable →)",
                    fontsize=11)
    ax1.set_title(
        "Venting Stress Π(γ, k)\n"
        "Near-horizontal contours show permeability dominates: "
        "1 decade of k = 10× Π change\n"
        f"Calibrated so Π = 1 at γ = {gamma_ref}°, k = {k_ref:.0e} m²",
        fontsize=11
    )
    ax1.legend(loc='lower left', fontsize=9)

    plt.tight_layout()
    fig1.savefig(os.path.join(fig_dir, "pi_contours.png"), dpi=150)
    print(f"Saved: pi_contours.png")

    # ==================================================================
    # Figure 2: Coupled Risk Surface with Dispersion Bands
    # ==================================================================

    fig2, ax2 = plt.subplots(figsize=(11, 7))

    # Risk index as filled contours
    risk_levels = np.linspace(0, 1, 40)
    cf2 = ax2.contourf(gammas, log_ks, risk, levels=risk_levels,
                        cmap='RdYlGn_r')

    # Π = 1 contour (white)
    ax2.contour(gammas, log_ks, Pi_grid, levels=[1.0],
                colors='white', linewidths=2.5, linestyles='-')
    # Label it
    ax2.text(-7.3, np.log10(k_ref) + 0.05, "Π = 1", color='white',
             fontsize=11, fontweight='bold')

    # Lofting boundary band
    ax2.axvspan(gamma_loft_steep, gamma_loft_shallow, alpha=0.20,
                color='yellow', label='Published lofting range')
    ax2.axvline(gamma_loft_nominal, color='yellow', linestyle='--',
                linewidth=2, alpha=0.8, label=f'Nominal boundary ({gamma_loft_nominal}°)')

    # --- 3σ Dispersion Bands ---
    # The GN&C system targets σ_γ ≈ 0.04° (so 3σ ≈ 0.12°).
    # Show this at three candidate nominal entry angles.
    sigma_gamma = 0.04  # degrees (1σ)
    candidate_nominals = [-6.0, -6.5, -7.0]
    band_colors = ['#ff6b6b', '#ffd93d', '#6bcB77']
    band_labels = ['Nominal γ = -6.0°', 'Nominal γ = -6.5°', 'Nominal γ = -7.0°']

    for g_nom, bc, bl in zip(candidate_nominals, band_colors, band_labels):
        # 3σ band
        g_lo = g_nom - 3 * sigma_gamma
        g_hi = g_nom + 3 * sigma_gamma

        # Draw as a vertical band spanning all k
        ax2.axvline(g_nom, color=bc, linewidth=2, alpha=0.9)
        ax2.axvspan(g_lo, g_hi, alpha=0.15, color=bc, label=f'{bl} ± 3σ')

    # Formatting
    cbar2 = fig2.colorbar(cf2, ax=ax2, label="Risk Index (0 = safe, 1 = high risk)")
    ax2.set_xlabel("Entry Flight Path Angle γ [deg]  (← steeper | shallower →)",
                    fontsize=11)
    ax2.set_ylabel("log₁₀(Permeability k) [m²]\n(← less permeable | more permeable →)",
                    fontsize=11)
    ax2.set_title(
        "Coupled Risk: Venting Failure × Loft/Skip Hazard\n"
        "Vertical bands show ±3σ FPA dispersion at candidate nominal entry angles\n"
        "risk = 1 − (1 − r_Π)(1 − r_loft)",
        fontsize=11
    )
    ax2.legend(loc='lower left', fontsize=8, ncol=2)

    plt.tight_layout()
    fig2.savefig(os.path.join(fig_dir, "coupled_risk_surface.png"), dpi=150)
    print(f"Saved: coupled_risk_surface.png")

    # ==================================================================
    # Figure 3: Cross-sections at fixed k
    # ==================================================================
    # Shows how risk varies with γ at specific permeabilities

    fig3, (ax3a, ax3b) = plt.subplots(1, 2, figsize=(13, 5.5))

    k_slices = [1e-10, 3e-11, 1e-11, 3e-12]
    k_colors = ['#27ae60', '#2980b9', '#e67e22', '#e74c3c']
    k_labels = ['k = 1e-10 (permeable)', 'k = 3e-11 (ref)',
                'k = 1e-11', 'k = 3e-12 (impermeable)']

    for k_val, kc, kl in zip(k_slices, k_colors, k_labels):
        # Find nearest k index
        k_idx = np.argmin(np.abs(ks - k_val))

        ax3a.plot(gammas, Pi_grid[k_idx, :], color=kc, linewidth=2, label=kl)
        ax3b.plot(gammas, risk[k_idx, :], color=kc, linewidth=2, label=kl)

    ax3a.axhline(1.0, color='black', linestyle='--', alpha=0.5)
    ax3a.set_yscale('log')
    ax3a.set_xlabel("γ [deg]")
    ax3a.set_ylabel("Π")
    ax3a.set_title("Π vs. γ at Fixed Permeability")
    ax3a.legend(fontsize=9)
    ax3a.grid(True, alpha=0.3, which='both')
    ax3a.axvspan(gamma_loft_steep, gamma_loft_shallow, alpha=0.1, color='red')

    ax3b.set_xlabel("γ [deg]")
    ax3b.set_ylabel("Risk Index")
    ax3b.set_title("Coupled Risk vs. γ at Fixed Permeability")
    ax3b.legend(fontsize=9)
    ax3b.grid(True, alpha=0.3)
    ax3b.axvspan(gamma_loft_steep, gamma_loft_shallow, alpha=0.1, color='red')

    # Mark candidate nominals
    for g_nom, bc in zip(candidate_nominals, band_colors):
        ax3a.axvline(g_nom, color=bc, alpha=0.5, linestyle=':')
        ax3b.axvline(g_nom, color=bc, alpha=0.5, linestyle=':')

    fig3.suptitle(
        "Cross-sections of the Risk Surface\n"
        "Left: venting stress only. Right: combined with loft hazard.",
        fontsize=11
    )
    plt.tight_layout()
    fig3.savefig(os.path.join(fig_dir, "risk_cross_sections.png"), dpi=150)
    print(f"Saved: risk_cross_sections.png")

    # ==================================================================
    # Print summary
    # ==================================================================

    print("\n" + "="*70)
    print("COUPLED RISK SURFACE — KEY OBSERVATIONS")
    print("="*70)

    print(f"\nCalibration: Π = 1 at γ = {gamma_ref}°, k = {k_ref:.0e} m²")
    print(f"Lofting boundary (nominal): {gamma_loft_nominal}°")
    print(f"Lofting boundary (range):   {gamma_loft_steep}° to {gamma_loft_shallow}°")
    print(f"EI FPA dispersion: σ_γ ≈ {sigma_gamma}° (3σ = {3*sigma_gamma:.2f}°)")

    print("\n--- Margin from lofting boundary ---")
    for g_nom in candidate_nominals:
        margin = gamma_loft_nominal - g_nom  # positive = safe margin
        n_sigma = margin / sigma_gamma
        print(f"  Nominal γ = {g_nom}°:  margin = {margin:.1f}°  "
              f"= {n_sigma:.0f}σ from boundary")

    print("\n--- Π at candidate nominals ---")
    print(f"{'γ_nom':>6}  {'k=1e-10':>8}  {'k=3e-11':>8}  "
          f"{'k=1e-11':>8}  {'k=3e-12':>8}")
    for g_nom in candidate_nominals:
        vals = []
        for k_val in k_slices:
            traj = sim.simulate_constant_gamma(g_nom)
            pi = va.compute_pi(traj, k_val)
            vals.append(pi)
        print(f"{g_nom:6.1f}  " + "  ".join(f"{v:8.2f}" for v in vals))

    print("\nKey finding: Moving vertically (1 decade in k) changes Π by 10×.")
    print("Moving horizontally (1° in γ) changes Π by ~50%.")
    print("The risk surface is dominated by permeability uncertainty.")

    plt.show()


if __name__ == "__main__":
    main()