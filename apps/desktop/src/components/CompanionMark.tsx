import { motion } from "framer-motion";

/** A small animated presence indicator used in the header and empty states. */
export function CompanionMark({
  size = 30,
  active = true,
  className = "",
}: {
  size?: number;
  active?: boolean;
  className?: string;
}) {
  return (
    <motion.div
      className={`orb shrink-0 ${className}`}
      style={{ width: size, height: size }}
      animate={
        active
          ? { scale: [1, 1.04, 1], rotate: [0, 2, 0] }
          : { scale: 1, opacity: 0.5 }
      }
      transition={{ duration: 5, repeat: Infinity, ease: "easeInOut" }}
      aria-hidden="true"
    />
  );
}
