import { motion } from 'framer-motion';
import { Ship, AlertTriangle, ShieldAlert, Lightbulb, TrendingUp, TrendingDown } from 'lucide-react';

const cards = [
  {
    label: 'Active Shipments',
    key: 'active_shipments',
    icon: Ship,
    gradient: 'kpi-blue',
    iconColor: 'text-brand-400',
    trend: '+3 this week',
    trendUp: true,
  },
  {
    label: 'High Risk',
    key: 'high_risk_shipments',
    icon: ShieldAlert,
    gradient: 'kpi-amber',
    iconColor: 'text-risk-medium',
    trend: null,
    trendUp: false,
  },
  {
    label: 'Open Incidents',
    key: 'open_incidents',
    icon: AlertTriangle,
    gradient: 'kpi-red',
    iconColor: 'text-risk-critical',
    trend: null,
    trendUp: false,
  },
  {
    label: 'AI Recommendations',
    key: 'total_recommendations',
    icon: Lightbulb,
    gradient: 'kpi-violet',
    iconColor: 'text-accent-violet',
    trend: 'actionable insights',
    trendUp: true,
  },
];

export default function KPICards({ stats }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      {cards.map((card, i) => {
        const Icon = card.icon;
        const value = stats?.[card.key] ?? '—';

        return (
          <motion.div
            key={card.key}
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.1, duration: 0.5 }}
            className={`glass-hover p-5 ${card.gradient}`}
          >
            <div className="flex items-start justify-between">
              <div>
                <p className="text-xs font-medium text-surface-400 uppercase tracking-wider mb-2">
                  {card.label}
                </p>
                <motion.p
                  key={value}
                  initial={{ opacity: 0, y: 5 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="text-3xl font-bold text-white"
                >
                  {value}
                </motion.p>
                {card.trend && (
                  <div className={`flex items-center gap-1 mt-2 text-xs ${
                    card.trendUp ? 'text-risk-low' : 'text-risk-critical'
                  }`}>
                    {card.trendUp
                      ? <TrendingUp className="w-3 h-3" />
                      : <TrendingDown className="w-3 h-3" />
                    }
                    <span>{card.trend}</span>
                  </div>
                )}
              </div>
              <div className={`p-2.5 rounded-xl bg-surface-800/60 ${card.iconColor}`}>
                <Icon className="w-5 h-5" />
              </div>
            </div>
          </motion.div>
        );
      })}
    </div>
  );
}
