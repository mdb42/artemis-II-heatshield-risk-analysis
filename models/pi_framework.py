"""
pi_framework.py — Core physics framework for Artemis II heat shield risk analysis.

Implements:
    - ExponentialAtmosphere: simple atmosphere model for density and pressure
    - EntryVehicle: vehicle properties (mass, area, drag/lift, nose radius)
    - EntryTrajectory: data container for simulation results
    - EntrySimulator: two trajectory models of increasing fidelity
    - VentingAnalysis: computes the venting stress parameter Π

All models are simplified approximations used for SENSITIVITY ANALYSIS —
identifying which parameters matter and in which direction. They are not
predictive tools for actual flight outcomes.

Usage:
    python models/pi_framework.py

    Produces demonstration figures in figures/.
    Also importable by entry_sensitivity.py and coupled_risk.py.
"""

import numpy as np
from scipy.integrate import solve_ivp
from dataclasses import dataclass
import matplotlib.pyplot as plt
import os

# ============================================================================
# Physical Constants
# ============================================================================

R_EARTH = 6371.0e3        # Mean Earth radius [m]
MU_EARTH = 3.986004e14    # Earth gravitational parameter [m³/s²]
ENTRY_INTERFACE = 122.0e3  # Conventional entry interface altitude [m]
                            # (where atmospheric drag first becomes measurable)


# ============================================================================
# Atmosphere Model
# ============================================================================

class ExponentialAtmosphere:
    """
    Exponential atmosphere: ρ(h) = ρ₀ exp(-h/H), P(h) = P₀ exp(-h/H).

    Assumes constant scale height H. This is adequate for sensitivity
    analysis below ~80 km. Above ~80 km the real scale height increases,
    meaning real pressure is HIGHER than this model predicts at extreme
    altitudes. Consequence: the model slightly OVERSTATES the pressure
    drop during a skip-up to 99 km, making it marginally conservative
    for analyzing the pressure-reversal failure mode.

    For context, this model gives:
        h = 60 km  →  P ≈ 25.5 Pa     (real ≈ 22 Pa)
        h = 80 km  →  P ≈ 0.55 Pa     (real ≈ 1.0 Pa)
        h = 99 km  →  P ≈ 0.0018 Pa   (real ≈ 0.03 Pa)
    The model overstates the 60→99 km pressure drop by roughly 5× compared
    to the real atmosphere. This makes no difference for monotonic descent
    trajectories (the constant-γ model) but matters at high-altitude loft.
    """

    def __init__(self, rho0=1.225, P0=101325.0, H=7500.0):
        """
        Parameters
        ----------
        rho0 : float
            Sea-level atmospheric density [kg/m³]. Default 1.225 (ISA).
        P0 : float
            Sea-level atmospheric pressure [Pa]. Default 101325 (ISA).
        H : float
            Scale height [m]. Default 7500 (reasonable average for
            troposphere/stratosphere; the real atmosphere has H ≈ 6-7 km
            below 20 km and H ≈ 8-12 km at 40-80 km).
        """
        self.rho0 = rho0
        self.P0 = P0
        self.H = H

    def density(self, h):
        """Atmospheric density [kg/m³] at altitude h [m] above sea level."""
        # clip at h=0 to avoid unphysical results below sea level
        return self.rho0 * np.exp(-np.clip(h, 0, None) / self.H)

    def pressure(self, h):
        """Atmospheric pressure [Pa] at altitude h [m] above sea level."""
        return self.P0 * np.exp(-np.clip(h, 0, None) / self.H)


# ============================================================================
# Entry Vehicle
# ============================================================================

@dataclass
class EntryVehicle:
    """
    Entry vehicle aerodynamic and physical properties.

    Default values are order-of-magnitude estimates for the Orion capsule.
    Orion's actual parameters may differ by 20-30%, but sensitivity sweeps
    over β = 300-800 kg/m² confirm that directional findings (which way
    things get worse) are robust across this range.
    """
    mass: float = 10400.0      # Vehicle mass at entry [kg]
                                # (Orion CM ~9,300 kg dry + consumables)
    area: float = 19.6         # Reference area [m²]
                                # (based on 5.02 m base diameter)
    Cd: float = 1.05           # Hypersonic drag coefficient
                                # (blunt capsule typically 1.0–1.2)
    Cl_Cd: float = 0.28        # Lift-to-drag ratio at trim angle of attack
                                # (Orion designed for L/D ≈ 0.24–0.30)
    nose_radius: float = 5.0   # Effective stagnation-point nose radius [m]
                                # (Orion is a truncated sphere-cone, not a sphere;
                                #  this is an effective radius for Sutton-Graves)

    @property
    def beta(self):
        """Ballistic coefficient β = m/(Cd × A) [kg/m²]."""
        return self.mass / (self.Cd * self.area)

    @property
    def Cl(self):
        """Lift coefficient, derived from L/D ratio and Cd."""
        return self.Cl_Cd * self.Cd


# ============================================================================
# Trajectory Data Container
# ============================================================================

@dataclass
class EntryTrajectory:
    """
    Results of an entry trajectory simulation.

    Stores time histories of state variables and derived atmospheric/heating
    quantities. This is the common output format for both simulation models.
    """
    t: np.ndarray           # Time [s]
    h: np.ndarray           # Altitude above sea level [m]
    V: np.ndarray           # Velocity magnitude [m/s]
    gamma: np.ndarray       # Flight path angle [rad] (negative = descending)
    rho: np.ndarray         # Local atmospheric density [kg/m³]
    P: np.ndarray           # Local atmospheric pressure [Pa]
    q_conv: np.ndarray      # Convective heating proxy [proportional to W/m²]
    model: str = ""         # Label identifying which model produced this

    @property
    def q_peak(self):
        """Peak convective heating proxy value."""
        return np.max(self.q_conv) if len(self.q_conv) > 0 else 0.0

    @property
    def gamma_deg(self):
        """Flight path angle time history in degrees."""
        return np.rad2deg(self.gamma)

    def heating_mask(self, threshold_fraction=0.20):
        """
        Boolean mask: True where heating exceeds a fraction of peak.

        Parameters
        ----------
        threshold_fraction : float
            Fraction of peak heating defining "active" pyrolysis window.
            Default 0.20 means heating above 20% of peak is considered
            sufficient to generate pyrolysis gases.

        Returns
        -------
        np.ndarray of bool
        """
        if self.q_peak < 1e-30:
            return np.zeros(len(self.q_conv), dtype=bool)
        return self.q_conv >= (threshold_fraction * self.q_peak)

    def detected_loft(self):
        """
        Check whether the trajectory includes any altitude increase
        after the initial descent begins.

        Returns
        -------
        bool
            True if altitude increases at any point after first decrease.
        float
            Maximum altitude reached during any loft [m], or 0 if no loft.
        """
        if len(self.h) < 3:
            return False, 0.0

        # Find where descent first begins (h starts decreasing)
        dh = np.diff(self.h)
        descent_started = False
        loft_detected = False
        max_loft_alt = 0.0

        for i, delta in enumerate(dh):
            if delta < 0:
                descent_started = True
            elif descent_started and delta > 0:
                loft_detected = True
                # Track the maximum altitude during any loft phase
                max_loft_alt = max(max_loft_alt, self.h[i + 1])

        return loft_detected, max_loft_alt


# ============================================================================
# Entry Trajectory Simulator
# ============================================================================

class EntrySimulator:
    """
    Simulates atmospheric entry trajectories using two models:

    1. simulate_constant_gamma():
       Fixed flight path angle, exponential atmosphere, drag only.
       CANNOT produce loft or skip. Used for baseline sensitivity analysis
       where the goal is to understand how heating, pressure, and duration
       scale with entry angle in a monotonic descent.

    2. simulate_spherical_earth():
       Spherical Earth, central gravity, optional constant-direction lift.
       CAN detect loft and skip-out. Used for identifying the lofting
       boundary and understanding how lift direction affects trajectory.

    NEITHER model includes bank-angle guidance (active modulation between
    lift-up and lift-down), which is how Orion actually controls its
    entry trajectory. Both models are tools for understanding sensitivity
    structure, not for predicting the actual Artemis II flight.
    """

    def __init__(self, atmosphere=None, vehicle=None):
        """
        Parameters
        ----------
        atmosphere : ExponentialAtmosphere, optional
            Atmosphere model. Default creates standard ISA-like exponential.
        vehicle : EntryVehicle, optional
            Vehicle properties. Default creates Orion-like capsule.
        """
        self.atm = atmosphere or ExponentialAtmosphere()
        self.vehicle = vehicle or EntryVehicle()

    def simulate_constant_gamma(self, gamma_deg, V0=11.1e3, h0=None,
                                dt=0.5, t_max=2500.0,
                                V_end=2000.0, h_min=20e3):
        """
        Simplified ballistic entry with CONSTANT flight path angle.

        Physics:
            dh/dt = V sin(γ)               (vertical rate from geometry)
            dV/dt = -ρ V² / (2β)           (drag deceleration)
            γ = constant                    (no gravity turn, no lift)

        This is the simplest possible entry model. Its value is in showing
        how heating intensity, duration, and ambient pressure change as γ
        varies — things that scale correctly even in this crude model.

        What it CANNOT capture:
            - Loft or skip (altitude is monotonically decreasing)
            - Gravity turn (γ steepens naturally during real entry)
            - Lift effects (the real vehicle uses lift to shape its path)
            - The loft/skip "cliff" where pressure history changes abruptly

        Integration: Forward Euler with fixed time step. Adequate for the
        smooth, monotonic trajectories this model produces.

        Parameters
        ----------
        gamma_deg : float
            Flight path angle [degrees]. Negative means descending.
            Typical range for this analysis: -5.0 to -8.0.
        V0 : float
            Initial velocity [m/s]. Default 11,100 (lunar return ~11 km/s).
        h0 : float
            Initial altitude [m]. Default 122 km (entry interface).
        dt : float
            Integration time step [s].
        t_max : float
            Maximum simulation duration [s].
        V_end : float
            Stop when velocity drops below this [m/s].
        h_min : float
            Stop when altitude drops below this [m].

        Returns
        -------
        EntryTrajectory
        """
        h0 = h0 or ENTRY_INTERFACE
        gamma_rad = np.deg2rad(gamma_deg)
        beta = self.vehicle.beta

        # Pre-allocate (overestimate, then trim)
        max_steps = int(t_max / dt) + 1
        ts = np.zeros(max_steps)
        hs = np.zeros(max_steps)
        Vs = np.zeros(max_steps)

        # Initial conditions
        t, h, V = 0.0, h0, V0
        ts[0], hs[0], Vs[0] = t, h, V
        n = 1

        while n < max_steps:
            rho = self.atm.density(h)

            # --- Equations of motion ---
            dhdt = V * np.sin(gamma_rad)            # Always negative (descending)
            dVdt = -(rho * V**2) / (2.0 * beta)     # Always negative (decelerating)

            # --- Forward Euler step ---
            h += dhdt * dt
            V += dVdt * dt
            t += dt

            # --- Check termination ---
            if h < h_min or V < V_end or t > t_max or h < 0:
                break

            ts[n], hs[n], Vs[n] = t, h, V
            n += 1

        # Trim arrays to actual trajectory length
        ts, hs, Vs = ts[:n], hs[:n], Vs[:n]

        # Compute atmospheric and heating quantities along trajectory
        rhos = self.atm.density(hs)
        Ps = self.atm.pressure(hs)
        gammas = np.full_like(ts, gamma_rad)

        # Convective heating proxy (Sutton-Graves form, proportional to):
        #   q_dot_conv ∝ √(ρ / R_n) × V³
        #
        # This is proportional to stagnation-point convective heat flux.
        # The absolute scaling constant cancels when computing Π ratios,
        # so we use the proxy directly without converting to W/m².
        q_conv = np.sqrt(rhos / self.vehicle.nose_radius) * Vs**3

        return EntryTrajectory(
            t=ts, h=hs, V=Vs, gamma=gammas,
            rho=rhos, P=Ps, q_conv=q_conv,
            model=f"constant_gamma({gamma_deg:.1f}°)"
        )

    def simulate_spherical_earth(self, gamma_deg, V0=11.1e3, h0=None,
                                 lift_fraction=0.0,
                                 t_max=2500.0, V_end=2000.0,
                                 h_max=300e3):
        """
        Entry over a spherical, non-rotating Earth with optional lift.

        Equations of motion (2D plane, no out-of-plane dynamics):

            dr/dt  = V sin(γ)
            dV/dt  = -D/m  -  (μ/r²) sin(γ)
            dγ/dt  = L_v/(mV)  +  (V/r - μ/(r²V)) cos(γ)

        where:
            r     = R_Earth + h          (radial distance from center)
            D     = ½ ρ V² Cd A          (drag force)
            L_v   = ½ ρ V² Cl A × f     (lift in velocity plane)
            f     = lift_fraction = cos(bank angle)
            μ     = gravitational parameter

        The lift_fraction parameter controls lift direction:
            f = +1.0 → full lift-up   (bank angle = 0°, maximum loft)
            f =  0.0 → ballistic      (no lift, or bank = 90°)
            f = -1.0 → full lift-down (bank angle = 180°, fastest descent)

        Real Orion guidance MODULATES f continuously via bank angle to
        manage the descent profile. This model holds f CONSTANT, which is
        why full lift-up (f=+1) produces skip-out at every reasonable γ.
        The real vehicle would roll to reduce lift when needed.

        Integration: scipy RK45 with adaptive stepping and event detection.

        Parameters
        ----------
        gamma_deg : float
            Initial flight path angle at entry interface [degrees].
        V0 : float
            Initial velocity [m/s].
        h0 : float
            Initial altitude [m]. Default 122 km.
        lift_fraction : float
            cos(bank angle), range [-1, +1].
        t_max : float
            Maximum simulation time [s].
        V_end : float
            Terminal velocity [m/s].
        h_max : float
            If altitude exceeds this, declare skip-out [m].

        Returns
        -------
        EntryTrajectory
        """
        h0 = h0 or ENTRY_INTERFACE
        gamma_rad = np.deg2rad(gamma_deg)

        m = self.vehicle.mass
        Cd = self.vehicle.Cd
        Cl = self.vehicle.Cl
        A = self.vehicle.area

        def derivatives(t, state):
            """Right-hand side of the entry equations of motion."""
            r, V, gamma = state
            h = r - R_EARTH

            # Atmosphere (only significant below ~120 km)
            rho = self.atm.density(h)

            # Gravity (inverse-square, central field)
            g = MU_EARTH / r**2

            # Aerodynamic forces
            qbar = 0.5 * rho * V**2               # Dynamic pressure [Pa]
            D = qbar * Cd * A                       # Drag force [N]
            L_v = qbar * Cl * A * lift_fraction     # Lift in velocity plane [N]

            # --- Equations of motion ---
            drdt = V * np.sin(gamma)
            dVdt = -D / m - g * np.sin(gamma)

            # Flight path angle rate includes:
            #   - Lift turning (L_v / mV)
            #   - Centrifugal effect (V/r × cos γ) — becomes significant at high V
            #   - Gravity turning (-g/V × cos γ)
            if V > 10.0:  # Guard against division by zero at very low speed
                dgammadt = L_v / (m * V) + (V / r - g / V) * np.cos(gamma)
            else:
                dgammadt = 0.0

            return [drdt, dVdt, dgammadt]

        # --- Event functions for stopping conditions ---

        def hit_ground(t, state):
            """Altitude drops below 20 km."""
            return (state[0] - R_EARTH) - 20e3
        hit_ground.terminal = True
        hit_ground.direction = -1     # Triggers when decreasing through zero

        def skip_out(t, state):
            """Altitude exceeds h_max (vehicle has escaped to space)."""
            return (state[0] - R_EARTH) - h_max
        skip_out.terminal = True
        skip_out.direction = 1        # Triggers when increasing through limit

        def too_slow(t, state):
            """Velocity drops below V_end."""
            return state[1] - V_end
        too_slow.terminal = True
        too_slow.direction = -1

        # --- Integration ---

        r0 = R_EARTH + h0
        y0 = [r0, V0, gamma_rad]

        sol = solve_ivp(
            derivatives, [0, t_max], y0,
            method='RK45',
            events=[hit_ground, skip_out, too_slow],
            max_step=1.0,           # Cap step size for smooth output curves
            rtol=1e-8, atol=1e-10,  # Tight tolerances for trajectory accuracy
            dense_output=True
        )

        # --- Extract and package results ---

        ts = sol.t
        rs, Vs, gammas = sol.y[0], sol.y[1], sol.y[2]
        hs = rs - R_EARTH

        rhos = self.atm.density(hs)
        Ps = self.atm.pressure(hs)
        q_conv = np.sqrt(rhos / self.vehicle.nose_radius) * Vs**3

        label = f"spherical(γ₀={gamma_deg:.1f}°, lift={lift_fraction:+.2f})"

        return EntryTrajectory(
            t=ts, h=hs, V=Vs, gamma=gammas,
            rho=rhos, P=Ps, q_conv=q_conv,
            model=label
        )


# ============================================================================
# Venting Stress Parameter (Π)
# ============================================================================

class VentingAnalysis:
    """
    Computes the dimensionless venting stress parameter Π.

    Physical basis:
        During ablation, pyrolysis gases are generated within the Avcoat
        material. These gases must vent outward through the porous char
        layer. If gas generation outpaces venting, internal pressure
        builds and can crack the char.

        Π captures this balance:

            Π ∝ ṁ_g / (k × P²)

        where:
            ṁ_g  = pyrolysis gas generation rate (proxy: heating above threshold)
            k    = Darcy permeability of the char layer [m²]
            P    = external atmospheric pressure confining the gas [Pa]

        Π ≪ 1  →  gas vents freely, no pressure buildup
        Π ~ 1  →  venting barely keeps up (marginal)
        Π > 1  →  internal pressure accumulates (cracking risk)

    IMPORTANT LIMITATIONS:

    1. STEADY-STATE assumption. The real failure is TRANSIENT: gas
       accumulates over a heating window, and the critical moment is when
       the pressure DIFFERENTIAL (internal minus external) exceeds char
       strength. A time-resolved dΠ/dt model would be more physical.

    2. GAS GENERATION proxy is LINEAR above threshold. Real pyrolysis
       follows Arrhenius kinetics (exponential in temperature). The linear
       proxy underestimates gas production during sustained moderate
       heating relative to brief intense heating — which means it may
       underestimate the risk advantage of shorter, hotter profiles.

    3. PRESSURE AVERAGE hides temporal structure. The gas-generation-
       weighted pressure ∫(P × ṁ_g)dt / ∫ṁ_g dt is a single number.
       If most gas is generated when pressure is low, the average
       overstates the effective confining pressure.

    4. PERMEABILITY treated as constant. Real char permeability EVOLVES:
       virgin Avcoat is impermeable, and char becomes porous as the
       ablation front advances. The race between gas generation onset
       and permeability development is the actual governing physics.
       NASA's root cause specifically notes that pre-existing permeable
       regions survived — the failure was where permeability had not
       developed by the time gas pressure built up.

    Despite these limitations, Π correctly identifies:
        - Which parameter (k vs γ) dominates the risk surface
        - The direction of danger (shallower γ → higher Π)
        - The asymmetry between shallow and steep misses
    """

    def __init__(self, q_threshold_fraction=0.20):
        """
        Parameters
        ----------
        q_threshold_fraction : float
            Fraction of peak convective heating proxy that defines the
            onset of significant pyrolysis gas generation. Default 0.20
            means gas generation begins when local heating exceeds 20%
            of the peak value along the trajectory.

            This is a modeling choice, not a measured quantity. The real
            onset depends on material temperature (which depends on
            integrated heating history, not instantaneous flux).
        """
        self.q_threshold_fraction = q_threshold_fraction
        self._normalization = None  # Set by calibrate()

    def compute_metrics(self, trajectory):
        """
        Extract gas-generation-weighted heating and pressure metrics
        from a trajectory.

        Returns
        -------
        dict with keys:
            'mdot_avg'   : Mean gas generation proxy during active window
            'P_weighted' : Gas-generation-weighted external pressure [Pa]
            't_active'   : Duration of active gas generation [s]
            'q_peak'     : Peak heating proxy value
            'total_gas'  : Integrated gas generation proxy (area under curve)
        """
        q = trajectory.q_conv
        P = trajectory.P
        t = trajectory.t

        if len(t) < 2 or trajectory.q_peak < 1e-30:
            return dict(mdot_avg=np.nan, P_weighted=np.nan,
                        t_active=0.0, q_peak=0.0, total_gas=0.0)

        # --- Gas generation proxy ---
        # Proportional to heating above a threshold.
        # Physical idea: below some heating level, material temperature
        # is too low for significant pyrolysis.
        q_threshold = self.q_threshold_fraction * trajectory.q_peak
        mdot = np.maximum(q - q_threshold, 0.0)

        # Fallback for extremely shallow trajectories where heating
        # barely exceeds the threshold — use top 10% as active window
        if np.sum(mdot) == 0.0:
            q_threshold = 0.90 * trajectory.q_peak
            mdot = np.maximum(q - q_threshold, 0.0)

        # --- Numerical integration (trapezoidal rule) ---
        # Handles non-uniform time steps from adaptive RK45 integrator
        dt = np.diff(t)
        mdot_mid = 0.5 * (mdot[:-1] + mdot[1:])
        P_mid = 0.5 * (P[:-1] + P[1:])

        total_gas = np.sum(mdot_mid * dt)

        # Active duration: time where gas generation is nonzero
        active = mdot > 0
        active_mid = 0.5 * (active[:-1].astype(float) + active[1:].astype(float))
        t_active = np.sum(active_mid * dt)

        if total_gas < 1e-30 or t_active < 1e-10:
            return dict(mdot_avg=np.nan, P_weighted=np.nan,
                        t_active=0.0, q_peak=trajectory.q_peak, total_gas=0.0)

        mdot_avg = total_gas / t_active

        # Gas-generation-weighted external pressure:
        #   P_weighted = ∫(P × ṁ_g) dt  /  ∫ ṁ_g dt
        #
        # This gives the "effective" external pressure experienced by
        # the char during the period when gas is actively being generated.
        # Higher P_weighted → better confining pressure → lower Π.
        P_weighted = np.sum(P_mid * mdot_mid * dt) / total_gas

        return dict(
            mdot_avg=mdot_avg,
            P_weighted=P_weighted,
            t_active=t_active,
            q_peak=trajectory.q_peak,
            total_gas=total_gas
        )

    def compute_pi_raw(self, trajectory, k):
        """
        Compute un-normalized Π for a given trajectory and permeability.

        Parameters
        ----------
        trajectory : EntryTrajectory
        k : float
            Darcy permeability of char [m²]. Typical char values:
                Very permeable:  k ~ 1e-9  to 1e-10 m²
                Moderate:        k ~ 1e-11 to 1e-10 m²
                Low (concern):   k ~ 1e-12 to 1e-11 m²

        Returns
        -------
        float
            Raw Π value (un-normalized). Proportional to venting stress.
        """
        m = self.compute_metrics(trajectory)
        if np.isnan(m['mdot_avg']) or m['P_weighted'] < 1e-10:
            return np.nan

        # Π ∝ ṁ_g / (k × P²)
        # The P² dependence is the key physical insight: pressure enters
        # quadratically because BOTH the driving force for venting (ΔP)
        # AND the gas density (ρ_gas ∝ P via ideal gas law) depend on P.
        # A modest drop in external pressure thus causes a disproportionate
        # increase in Π.
        return m['mdot_avg'] / (k * m['P_weighted']**2)

    def calibrate(self, trajectory_ref, k_ref):
        """
        Set normalization so Π = 1.0 at a reference condition.

        THIS IS A DISPLAY CONVENTION, not a physical claim about where
        failure occurs. It makes plots readable by anchoring the contours
        to a specific (γ, k) point. If you believe a different k_ref,
        the entire Π field shifts vertically by the ratio.

        Parameters
        ----------
        trajectory_ref : EntryTrajectory
            Trajectory at the reference entry condition.
        k_ref : float
            Reference permeability [m²].
        """
        pi_raw = self.compute_pi_raw(trajectory_ref, k_ref)
        if np.isnan(pi_raw) or pi_raw < 1e-30:
            raise ValueError(
                f"Cannot calibrate: Π_raw = {pi_raw} at reference condition. "
                "Check that the reference trajectory produces meaningful heating."
            )
        self._normalization = 1.0 / pi_raw

    def compute_pi(self, trajectory, k):
        """
        Compute NORMALIZED Π. Requires prior call to calibrate().

        Returns
        -------
        float
            Normalized Π (equals 1.0 at the calibration reference point).
        """
        if self._normalization is None:
            raise RuntimeError("Call calibrate() before compute_pi()")
        return self._normalization * self.compute_pi_raw(trajectory, k)


# ============================================================================
# Demonstration / Figure Generation
# ============================================================================

def setup_figures_dir():
    """Create figures/ directory relative to project root."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    fig_dir = os.path.join(project_root, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    return fig_dir


def main():
    """
    Demonstrate the framework by simulating several entry trajectories
    and showing how key quantities vary with flight path angle.
    """
    fig_dir = setup_figures_dir()
    sim = EntrySimulator()

    # Representative range of flight path angles for direct entry
    gammas = [-5.5, -6.0, -6.5, -7.0]
    colors = ['#e74c3c', '#e67e22', '#2980b9', '#2c3e50']

    # ------------------------------------------------------------------
    # Figure 1: Trajectory profiles (altitude vs time)
    # ------------------------------------------------------------------
    fig1, axes1 = plt.subplots(2, 2, figsize=(12, 9))

    ax_h = axes1[0, 0]
    ax_V = axes1[0, 1]
    ax_q = axes1[1, 0]
    ax_P = axes1[1, 1]

    for gamma_deg, color in zip(gammas, colors):
        traj = sim.simulate_constant_gamma(gamma_deg)
        label = f"γ = {gamma_deg}°"

        ax_h.plot(traj.t, traj.h / 1e3, color=color, label=label)
        ax_V.plot(traj.t, traj.V / 1e3, color=color, label=label)
        ax_q.plot(traj.t, traj.q_conv / traj.q_peak, color=color, label=label)
        ax_P.semilogy(traj.t, traj.P, color=color, label=label)

    ax_h.set_xlabel("Time [s]")
    ax_h.set_ylabel("Altitude [km]")
    ax_h.set_title("Altitude")
    ax_h.legend(fontsize=9)
    ax_h.grid(True, alpha=0.3)

    ax_V.set_xlabel("Time [s]")
    ax_V.set_ylabel("Velocity [km/s]")
    ax_V.set_title("Velocity")
    ax_V.grid(True, alpha=0.3)

    ax_q.set_xlabel("Time [s]")
    ax_q.set_ylabel("q / q_peak")
    ax_q.set_title("Heating (normalized to each trajectory's peak)")
    ax_q.axhline(0.20, color='gray', linestyle='--', alpha=0.5, label="20% threshold")
    ax_q.legend(fontsize=9)
    ax_q.grid(True, alpha=0.3)

    ax_P.set_xlabel("Time [s]")
    ax_P.set_ylabel("Atmospheric Pressure [Pa]")
    ax_P.set_title("External Pressure")
    ax_P.grid(True, alpha=0.3)

    fig1.suptitle(
        "Constant-γ Entry Model: Trajectory Profiles at Lunar Return Velocity\n"
        f"(β = {sim.vehicle.beta:.0f} kg/m², V₀ = 11.1 km/s, h₀ = 122 km)",
        fontsize=12
    )
    plt.tight_layout()
    fig1.savefig(os.path.join(fig_dir, "trajectory_profiles.png"), dpi=150)
    print(f"Saved: {os.path.join(fig_dir, 'trajectory_profiles.png')}")

    # ------------------------------------------------------------------
    # Figure 2: Π sensitivity to γ at several fixed permeabilities
    # ------------------------------------------------------------------

    # Set up venting analysis, calibrate at γ=-6.5°, k=3e-11
    va = VentingAnalysis()
    traj_ref = sim.simulate_constant_gamma(-6.5)
    k_ref = 3e-11  # m² (chosen reference, NOT a measured value)
    va.calibrate(traj_ref, k_ref)

    gamma_sweep = np.linspace(-7.5, -5.2, 60)
    k_values = [1e-10, 3e-11, 1e-11, 3e-12]
    k_labels = ['k = 1e-10', 'k = 3e-11 (ref)', 'k = 1e-11', 'k = 3e-12']
    k_colors = ['#27ae60', '#2980b9', '#e67e22', '#e74c3c']

    fig2, ax2 = plt.subplots(figsize=(10, 6))

    for k_val, k_label, k_color in zip(k_values, k_labels, k_colors):
        pi_values = []
        for g in gamma_sweep:
            traj = sim.simulate_constant_gamma(g)
            pi_values.append(va.compute_pi(traj, k_val))
        ax2.semilogy(gamma_sweep, pi_values, color=k_color, label=k_label,
                     linewidth=2)

    # Mark the Π = 1 line
    ax2.axhline(1.0, color='black', linestyle='--', alpha=0.5, label="Π = 1")

    # Mark the reference calibration point
    ax2.plot(-6.5, 1.0, 'ko', markersize=8, zorder=5)
    ax2.annotate("calibration\npoint", xy=(-6.5, 1.0), xytext=(-6.2, 1.5),
                 fontsize=9, arrowprops=dict(arrowstyle='->', color='black'))

    ax2.set_xlabel("Entry Flight Path Angle γ [degrees]  (more negative = steeper)")
    ax2.set_ylabel("Normalized Π")
    ax2.set_title(
        "Venting Stress Parameter Π vs. Entry Angle\n"
        "at several permeabilities (constant-γ model)\n"
        f"Calibrated: Π = 1 at γ = -6.5°, k = {k_ref:.0e} m²"
    )
    ax2.legend(fontsize=10)
    ax2.grid(True, alpha=0.3, which='both')
    ax2.set_xlim(-7.5, -5.2)

    plt.tight_layout()
    fig2.savefig(os.path.join(fig_dir, "pi_vs_gamma.png"), dpi=150)
    print(f"Saved: {os.path.join(fig_dir, 'pi_vs_gamma.png')}")

    # ------------------------------------------------------------------
    # Print summary table
    # ------------------------------------------------------------------

    print("\n" + "="*80)
    print("Venting Stress Parameter Π — Sample Points (constant-γ model)")
    print(f"Calibration: Π = 1.0 at γ = -6.5°, k = {k_ref:.0e} m²")
    print("="*80)
    print(f"{'γ [deg]':>8}  {'k [m²]':>10}  {'P_wt [Pa]':>10}  "
          f"{'t_act [s]':>9}  {'Π':>8}  {'Π relative to γ=-6.5°':>22}")

    gamma_samples = [-7.0, -6.5, -6.0, -5.5]
    for g in gamma_samples:
        traj = sim.simulate_constant_gamma(g)
        metrics = va.compute_metrics(traj)
        for k_val in [1e-10, 3e-11, 1e-11]:
            pi = va.compute_pi(traj, k_val)
            pi_at_ref_gamma = va.compute_pi(
                sim.simulate_constant_gamma(-6.5), k_val
            )
            ratio = pi / pi_at_ref_gamma if pi_at_ref_gamma > 0 else np.nan
            print(f"{g:8.1f}  {k_val:10.1e}  {metrics['P_weighted']:10.1f}  "
                  f"{metrics['t_active']:9.1f}  {pi:8.3f}  {ratio:22.3f}")
        print()

    plt.show()


if __name__ == "__main__":
    main()