"""
entry_sensitivity.py — Entry corridor and flight path angle sensitivity analysis.

Uses the framework from pi_framework.py to:

    1. Identify the ballistic lofting boundary (the FPA where an unlifted
       capsule first begins to loft/skip) using the spherical-Earth model.
    2. Compare trajectory behavior with lift-up, ballistic, and lift-down
       configurations — demonstrating why "lofted direct entry" requires
       active guidance.
    3. Quantify how heating, pressure, duration, and Π vary across the
       plausible direct-entry FPA range.
    4. Show sensitivity to ballistic coefficient β.

Usage:
    python models/entry_sensitivity.py

    Produces figures in figures/.

Requires: pi_framework.py in the same directory.
"""

import numpy as np
import matplotlib.pyplot as plt
import os
import sys

# Allow importing pi_framework from the same directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_framework import (
    ExponentialAtmosphere, EntryVehicle, EntrySimulator,
    VentingAnalysis, EntryTrajectory, setup_figures_dir
)


# ============================================================================
# 1. Lofting Boundary Identification
# ============================================================================

def find_lofting_boundary(simulator, gamma_range=(-7.0, -5.0),
                          resolution=0.05, lift_fraction=0.0):
    """
    Find the flight path angle where ballistic loft first occurs.

    Method: sweep γ from steep to shallow using the spherical-Earth model.
    At each γ, check whether the trajectory includes any altitude increase
    after initial descent. The shallowest γ with NO loft is the boundary.

    Parameters
    ----------
    simulator : EntrySimulator
    gamma_range : tuple of (steep, shallow) in degrees
    resolution : float
        Step size in degrees for the sweep.
    lift_fraction : float
        Lift setting for the sweep (0.0 = ballistic).

    Returns
    -------
    boundary : float
        Approximate γ [degrees] where lofting first occurs.
    results : list of dict
        Sweep data: γ, loft detected, max loft altitude.
    """
    gammas = np.arange(gamma_range[0], gamma_range[1], resolution)
    results = []

    for g in gammas:
        traj = simulator.simulate_spherical_earth(g, lift_fraction=lift_fraction)
        lofted, max_alt = traj.detected_loft()
        results.append({
            'gamma_deg': g,
            'lofted': lofted,
            'max_loft_alt': max_alt,
            'final_h': traj.h[-1],
            'max_h': np.max(traj.h),
        })

    # Find the transition: last γ with no loft → first γ with loft
    boundary = gamma_range[1]  # Default if no loft found
    for i, r in enumerate(results):
        if r['lofted']:
            if i > 0:
                # Boundary is between this γ and the previous one
                boundary = 0.5 * (results[i-1]['gamma_deg'] + r['gamma_deg'])
            else:
                boundary = r['gamma_deg']
            break

    return boundary, results


# ============================================================================
# 2. Lift Direction Comparison
# ============================================================================

def compare_lift_configurations(simulator, gamma_deg=-6.0):
    """
    Simulate the same entry with lift-up, ballistic, and lift-down.

    This demonstrates the critical finding: at lunar return velocity
    with full lift-up, the vehicle skips out regardless of entry angle
    in the -5.7° to -6.5° range. This is why Orion's "lofted direct
    entry" requires active bank angle modulation — it cannot fly full
    lift-up even briefly without risking skip-out.

    Parameters
    ----------
    simulator : EntrySimulator
    gamma_deg : float
        Entry flight path angle [degrees].

    Returns
    -------
    dict mapping label to EntryTrajectory
    """
    configs = {
        'Lift-down (f=-1)': -1.0,
        'Ballistic (f=0)': 0.0,
        'Lift-up (f=+1)': +1.0,
    }

    trajectories = {}
    for label, f in configs.items():
        traj = simulator.simulate_spherical_earth(
            gamma_deg, lift_fraction=f, h_max=300e3
        )
        trajectories[label] = traj

    return trajectories


# ============================================================================
# 3. FPA Sensitivity Sweep
# ============================================================================

def fpa_sensitivity_sweep(simulator, venting, gamma_range=(-7.5, -5.3),
                          n_points=60, k_ref=3e-11):
    """
    Sweep entry flight path angle and compute how key quantities vary.

    For each γ, uses the constant-γ model (which gives clean monotonic
    sensitivity — no loft artifacts) and computes:
        - Peak heating proxy
        - Heating duration (above 20% threshold)
        - Gas-generation-weighted pressure
        - Integrated heat load proxy
        - Normalized Π at several permeabilities

    Parameters
    ----------
    simulator : EntrySimulator
    venting : VentingAnalysis (must be pre-calibrated)
    gamma_range : tuple of (steepest, shallowest) degrees
    n_points : int
    k_ref : float
        Reference permeability for Π computation [m²].

    Returns
    -------
    dict of arrays keyed by quantity name, plus 'gammas' array.
    """
    gammas = np.linspace(gamma_range[0], gamma_range[1], n_points)

    # Storage for sweep results
    data = {
        'gammas': gammas,
        'q_peak': np.zeros(n_points),
        't_active': np.zeros(n_points),
        'P_weighted': np.zeros(n_points),
        'total_gas': np.zeros(n_points),
        'pi_at_kref': np.zeros(n_points),
    }

    for i, g in enumerate(gammas):
        traj = simulator.simulate_constant_gamma(g)
        metrics = venting.compute_metrics(traj)

        data['q_peak'][i] = metrics['q_peak']
        data['t_active'][i] = metrics['t_active']
        data['P_weighted'][i] = metrics['P_weighted']
        data['total_gas'][i] = metrics['total_gas']
        data['pi_at_kref'][i] = venting.compute_pi(traj, k_ref)

    return data


# ============================================================================
# Main: Generate Figures
# ============================================================================

def main():
    fig_dir = setup_figures_dir()
    sim = EntrySimulator()

    # ------------------------------------------------------------------
    # Figure 1: Lofting Boundary — Altitude histories near the boundary
    # ------------------------------------------------------------------

    print("Finding ballistic lofting boundary...")
    boundary, sweep_results = find_lofting_boundary(sim, resolution=0.02)
    print(f"Ballistic lofting boundary: γ ≈ {boundary:.2f}°")

    # Plot trajectories near the boundary
    boundary_gammas = np.arange(boundary - 0.3, boundary + 0.5, 0.1)
    cmap = plt.cm.RdYlBu_r  # Red = shallow (dangerous), Blue = steep (safe)

    fig1, (ax1a, ax1b) = plt.subplots(1, 2, figsize=(14, 6))

    for g in boundary_gammas:
        traj = sim.simulate_spherical_earth(g, lift_fraction=0.0)
        color = cmap((g - boundary_gammas[0]) / (boundary_gammas[-1] - boundary_gammas[0]))
        lofted, max_alt = traj.detected_loft()
        style = '--' if lofted else '-'
        ax1a.plot(traj.t, traj.h / 1e3, color=color, linestyle=style,
                  label=f"γ={g:.1f}°" + (" [lofts]" if lofted else ""))

    ax1a.set_xlabel("Time [s]")
    ax1a.set_ylabel("Altitude [km]")
    ax1a.set_title(f"Ballistic Entry Near Lofting Boundary (γ ≈ {boundary:.2f}°)")
    ax1a.legend(fontsize=8, loc='upper right')
    ax1a.grid(True, alpha=0.3)
    ax1a.set_ylim(0, 200)

    # Show max altitude vs γ from the sweep
    sweep_gammas = [r['gamma_deg'] for r in sweep_results]
    sweep_maxh = [r['max_h'] / 1e3 for r in sweep_results]
    sweep_lofted = [r['lofted'] for r in sweep_results]

    ax1b.scatter(
        [g for g, l in zip(sweep_gammas, sweep_lofted) if not l],
        [h for h, l in zip(sweep_maxh, sweep_lofted) if not l],
        c='#2980b9', s=15, label='No loft', zorder=3
    )
    ax1b.scatter(
        [g for g, l in zip(sweep_gammas, sweep_lofted) if l],
        [h for h, l in zip(sweep_maxh, sweep_lofted) if l],
        c='#e74c3c', s=15, label='Loft detected', zorder=3
    )
    ax1b.axvline(boundary, color='black', linestyle='--', alpha=0.5,
                 label=f'Boundary ≈ {boundary:.2f}°')
    ax1b.set_xlabel("Entry Flight Path Angle γ [degrees]")
    ax1b.set_ylabel("Maximum Altitude [km]")
    ax1b.set_title("Lofting Boundary: Maximum Altitude vs. γ\n(ballistic, spherical Earth)")
    ax1b.legend(fontsize=9)
    ax1b.grid(True, alpha=0.3)

    fig1.suptitle(
        "Ballistic Lofting Boundary at Lunar Return Velocity\n"
        f"(β = {sim.vehicle.beta:.0f} kg/m², V₀ = 11.1 km/s, no lift)",
        fontsize=12, y=1.02
    )
    plt.tight_layout()
    fig1.savefig(os.path.join(fig_dir, "lofting_boundary.png"),
                 dpi=150, bbox_inches='tight')
    print(f"Saved: lofting_boundary.png")

    # ------------------------------------------------------------------
    # Figure 2: Lift Direction Comparison
    # ------------------------------------------------------------------
    # Test at several γ values to show that lift-up always skips out

    test_gammas = [-5.8, -6.0, -6.5]
    fig2, axes2 = plt.subplots(1, len(test_gammas), figsize=(5*len(test_gammas), 5))

    lift_colors = {
        'Lift-down (f=-1)': '#2980b9',
        'Ballistic (f=0)': '#2c3e50',
        'Lift-up (f=+1)': '#e74c3c',
    }

    for ax, g in zip(axes2, test_gammas):
        trajs = compare_lift_configurations(sim, gamma_deg=g)

        for label, traj in trajs.items():
            lofted, max_alt = traj.detected_loft()
            skip_note = ""
            if max_alt > 200e3:
                skip_note = " [SKIP-OUT]"
            elif lofted:
                skip_note = f" [loft to {max_alt/1e3:.0f} km]"

            ax.plot(traj.t, traj.h / 1e3, color=lift_colors[label],
                    label=label + skip_note, linewidth=2)

        ax.set_xlabel("Time [s]")
        ax.set_ylabel("Altitude [km]")
        ax.set_title(f"γ₀ = {g}°")
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
        ax.set_ylim(0, 250)

    fig2.suptitle(
        "Lift Direction Comparison at Lunar Return Velocity\n"
        "Full lift-up causes skip-out; 'lofted direct entry' requires guidance modulation",
        fontsize=12
    )
    plt.tight_layout()
    fig2.savefig(os.path.join(fig_dir, "lift_comparison.png"), dpi=150)
    print(f"Saved: lift_comparison.png")

    # ------------------------------------------------------------------
    # Figure 3: FPA Sensitivity Sweep (constant-γ model)
    # ------------------------------------------------------------------

    print("\nRunning FPA sensitivity sweep...")
    va = VentingAnalysis()
    traj_ref = sim.simulate_constant_gamma(-6.5)
    k_ref = 3e-11
    va.calibrate(traj_ref, k_ref)

    sweep = fpa_sensitivity_sweep(sim, va, gamma_range=(-7.5, -5.3), n_points=80)

    # Normalize each quantity to its value at γ = -6.5° for easy comparison
    idx_ref = np.argmin(np.abs(sweep['gammas'] - (-6.5)))

    fig3, axes3 = plt.subplots(2, 2, figsize=(12, 9))

    # Top-left: Peak heating and total heat load (normalized)
    ax = axes3[0, 0]
    qp_norm = sweep['q_peak'] / sweep['q_peak'][idx_ref]
    tg_norm = sweep['total_gas'] / sweep['total_gas'][idx_ref]
    ax.plot(sweep['gammas'], qp_norm, 'b-', linewidth=2, label='Peak heating')
    ax.plot(sweep['gammas'], tg_norm, 'r-', linewidth=2, label='Total heat load proxy')
    ax.axvline(-6.5, color='gray', linestyle=':', alpha=0.5)
    ax.axhline(1.0, color='gray', linestyle=':', alpha=0.5)
    ax.set_ylabel("Relative to γ = -6.5°")
    ax.set_title("Heating: Peak vs. Integrated")
    ax.legend(fontsize=9)
    ax.grid(True, alpha=0.3)

    # Top-right: Heating duration
    ax = axes3[0, 1]
    ta_norm = sweep['t_active'] / sweep['t_active'][idx_ref]
    ax.plot(sweep['gammas'], ta_norm, 'g-', linewidth=2)
    ax.axvline(-6.5, color='gray', linestyle=':', alpha=0.5)
    ax.axhline(1.0, color='gray', linestyle=':', alpha=0.5)
    ax.set_ylabel("Relative to γ = -6.5°")
    ax.set_title("Heating Duration (above 20% threshold)")
    ax.grid(True, alpha=0.3)

    # Bottom-left: Gas-weighted pressure
    ax = axes3[1, 0]
    pw_norm = sweep['P_weighted'] / sweep['P_weighted'][idx_ref]
    ax.plot(sweep['gammas'], pw_norm, 'm-', linewidth=2)
    ax.axvline(-6.5, color='gray', linestyle=':', alpha=0.5)
    ax.axhline(1.0, color='gray', linestyle=':', alpha=0.5)
    ax.set_xlabel("Entry Flight Path Angle γ [degrees]")
    ax.set_ylabel("Relative to γ = -6.5°")
    ax.set_title("External Pressure During Gas Generation")
    ax.grid(True, alpha=0.3)

    # Bottom-right: Π
    ax = axes3[1, 1]
    pi_norm = sweep['pi_at_kref'] / sweep['pi_at_kref'][idx_ref]
    ax.plot(sweep['gammas'], pi_norm, 'k-', linewidth=2)
    ax.axvline(-6.5, color='gray', linestyle=':', alpha=0.5)
    ax.axhline(1.0, color='gray', linestyle=':', alpha=0.5)
    ax.set_xlabel("Entry Flight Path Angle γ [degrees]")
    ax.set_ylabel("Π relative to γ = -6.5°")
    ax.set_title("Venting Stress Π (at k = 3e-11 m²)")
    ax.grid(True, alpha=0.3)

    fig3.suptitle(
        "Sensitivity of Heating and Venting Metrics to Entry Angle\n"
        "(constant-γ model — shows monotonic sensitivity, not loft behavior)",
        fontsize=12
    )
    plt.tight_layout()
    fig3.savefig(os.path.join(fig_dir, "fpa_sensitivity.png"), dpi=150)
    print(f"Saved: fpa_sensitivity.png")

    # ------------------------------------------------------------------
    # Figure 4: Ballistic Coefficient Sensitivity
    # ------------------------------------------------------------------
    # Show that the directional findings are robust across β

    print("\nRunning ballistic coefficient sensitivity...")

    beta_configs = [
        (8000.0, 19.6, 1.05, "β≈390"),   # Lighter vehicle
        (10400.0, 19.6, 1.05, "β≈506"),   # Nominal
        (12000.0, 19.6, 1.05, "β≈583"),   # Heavier vehicle
        (10400.0, 19.6, 0.80, "β≈663"),   # Lower Cd (higher β)
    ]

    fig4, ax4 = plt.subplots(figsize=(10, 6))
    beta_colors = ['#3498db', '#2c3e50', '#e74c3c', '#9b59b6']

    for (mass, area, cd, label), color in zip(beta_configs, beta_colors):
        vehicle = EntryVehicle(mass=mass, area=area, Cd=cd)
        sim_v = EntrySimulator(vehicle=vehicle)
        va_v = VentingAnalysis()

        # Calibrate for this vehicle at γ=-6.5°, same k_ref
        tref = sim_v.simulate_constant_gamma(-6.5)
        va_v.calibrate(tref, k_ref)

        gammas = np.linspace(-7.5, -5.3, 50)
        pis = [va_v.compute_pi(sim_v.simulate_constant_gamma(g), k_ref)
               for g in gammas]

        ax4.semilogy(gammas, pis, color=color, linewidth=2,
                     label=f"{label} (β={vehicle.beta:.0f} kg/m²)")

    ax4.axhline(1.0, color='black', linestyle='--', alpha=0.5, label="Π = 1")
    ax4.set_xlabel("Entry Flight Path Angle γ [degrees]")
    ax4.set_ylabel("Normalized Π (each calibrated at γ=-6.5°)")
    ax4.set_title(
        "Π vs. γ Across Ballistic Coefficients\n"
        "Directional sensitivity is consistent: shallower → higher Π"
    )
    ax4.legend(fontsize=9)
    ax4.grid(True, alpha=0.3, which='both')
    plt.tight_layout()
    fig4.savefig(os.path.join(fig_dir, "beta_sensitivity.png"), dpi=150)
    print(f"Saved: beta_sensitivity.png")

    # ------------------------------------------------------------------
    # Print key sensitivity numbers
    # ------------------------------------------------------------------

    print("\n" + "="*70)
    print("FPA SENSITIVITY SUMMARY (constant-γ model, k = 3e-11 m²)")
    print("="*70)

    # Compute at specific points relative to -6.5° baseline
    ref_metrics = va.compute_metrics(sim.simulate_constant_gamma(-6.5))
    ref_pi = va.compute_pi(sim.simulate_constant_gamma(-6.5), k_ref)

    offsets = [+1.0, +0.5, +0.12, 0.0, -0.12, -0.5, -1.0]
    print(f"\n{'Δγ':>6}  {'γ':>7}  {'q_peak':>8}  {'t_active':>8}  "
          f"{'P_wt':>8}  {'Π':>8}  {'Π/Π_ref':>8}")
    print(f"{'[deg]':>6}  {'[deg]':>7}  {'[rel]':>8}  {'[rel]':>8}  "
          f"{'[rel]':>8}  {'':>8}  {'':>8}")

    for dg in offsets:
        g = -6.5 + dg
        traj = sim.simulate_constant_gamma(g)
        m = va.compute_metrics(traj)
        pi = va.compute_pi(traj, k_ref)
        print(f"{dg:+6.2f}  {g:7.2f}  "
              f"{m['q_peak']/ref_metrics['q_peak']:8.3f}  "
              f"{m['t_active']/ref_metrics['t_active']:8.3f}  "
              f"{m['P_weighted']/ref_metrics['P_weighted']:8.3f}  "
              f"{pi:8.3f}  "
              f"{pi/ref_pi:8.3f}")

    # Note the asymmetry
    pi_plus05 = va.compute_pi(sim.simulate_constant_gamma(-6.0), k_ref)
    pi_minus05 = va.compute_pi(sim.simulate_constant_gamma(-7.0), k_ref)
    pct_up = 100 * (pi_plus05 / ref_pi - 1)
    pct_dn = 100 * (1 - pi_minus05 / ref_pi)
    print(f"\nAsymmetry around γ = -6.5°:")
    print(f"  +0.5° (shallower): Π increases by {pct_up:.1f}%")
    print(f"  -0.5° (steeper):   Π decreases by {pct_dn:.1f}%")
    print(f"  Shallower misses are worse — and this is ONLY the monotonic")
    print(f"  sensitivity. The loft/skip cliff (not captured by this model)")
    print(f"  makes the shallow side dramatically more dangerous.")

    # Note the 3σ dispersion effect
    pi_3sig = va.compute_pi(sim.simulate_constant_gamma(-6.5 + 0.12), k_ref)
    print(f"\n3σ dispersion (+0.12°): Π × {pi_3sig/ref_pi:.3f}  "
          f"(negligible for this failure mode)")

    print(f"\nBallistic lofting boundary (this model): γ ≈ {boundary:.2f}°")
    print(f"Published range (Rea et al. 2016): γ ≈ -5.4° to -6.2°")

    plt.show()


if __name__ == "__main__":
    main()